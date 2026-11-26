import os
import stat
import tempfile
import unittest
from pathlib import Path
from types import ModuleType
from unittest.mock import patch

from fermah_preflight.audit import run_unified_audit
from fermah_preflight.diagnostics import (
    DiagnosticStatus,
    audit_configuration,
    default_config_path,
)
from fermah_preflight.diagnostics.config_audit import _get_toml_parser


class ConfigurationAuditTests(unittest.TestCase):
    def audit_text(self, text: str, filename: str = "prover-node-config.toml"):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        path = Path(directory.name) / filename
        path.write_text(text, encoding="utf-8")
        return path, audit_configuration(path)

    @staticmethod
    def by_id(results, check_id: str):
        return next(result for result in results if result.check_id == check_id)

    def test_valid_toml_sections_and_documented_fields_pass(self) -> None:
        _, results = self.audit_text(
            """
[prover_node_machine]
name = "test-node"
endpoint = "https://example.invalid/prover"

[keystore]
key_name = "test-key-alias"

[contracts]

[hardware]
cpu = 8
ram = 64
ssd = 512
gpu = 2

[zksync]
root_path = "/tmp/test-root"
storage_bucket = "test-bucket"

[zksync.CP]
num_workers = 4
max_gpu_vram_allocation = 24

[telemetry]
interval = 15
layers = ["metrics", "traces"]
mode = "otlp"

[telemetry.export]
endpoint = "https://telemetry.example.invalid"
"""
        )

        self.assertTrue(all(result.status is DiagnosticStatus.PASS for result in results))
        telemetry = self.by_id(results, "config.telemetry")
        self.assertIn("Logs inclusion: not detected", " ".join(telemetry.evidence))

    def test_invalid_toml_reports_location_without_echoing_file_contents(self) -> None:
        _, results = self.audit_text(
            '[keystore]\npassword = "redaction-test-value"\n[telemetry\n'
        )

        self.assertEqual(len(results), 1)
        self.assertEqual(results[0].status, DiagnosticStatus.FAIL)
        output = " ".join(results[0].evidence)
        self.assertIn("TOML syntax error at line", output)
        self.assertNotIn("redaction-test-value", output)
        self.assertNotIn("password", output)
        self.assertTrue(results[0].remediation)

    def test_missing_file_is_a_warning_and_is_not_created(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "missing.toml"
            results = audit_configuration(path)

        self.assertEqual(len(results), 1)
        self.assertEqual(results[0].status, DiagnosticStatus.WARNING)
        self.assertFalse(path.exists())
        self.assertIn("No file was created or modified.", results[0].evidence)

    def test_oversized_file_is_rejected_before_opening(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "large.toml"
            path.write_bytes(b"x" * (1024 * 1024 + 1))
            with (
                patch(
                    "fermah_preflight.diagnostics.config_audit.Path.open"
                ) as path_open,
                patch("os.open") as os_open,
            ):
                results = audit_configuration(path)

        self.assertEqual(len(results), 1)
        self.assertEqual(results[0].status, DiagnosticStatus.WARNING)
        self.assertIn("1 MiB", results[0].explanation)
        path_open.assert_not_called()
        os_open.assert_not_called()

    def test_non_regular_file_is_rejected_before_opening(self) -> None:
        fifo_stat = os.stat_result(
            (stat.S_IFIFO | 0o600, 0, 0, 1, 0, 0, 0, 0, 0, 0)
        )
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "pipe.toml"
            with (
                patch(
                    "fermah_preflight.diagnostics.config_audit.Path.lstat",
                    return_value=fifo_stat,
                ),
                patch(
                    "fermah_preflight.diagnostics.config_audit.Path.open"
                ) as path_open,
                patch("os.open") as os_open,
            ):
                results = audit_configuration(path)

        self.assertEqual(len(results), 1)
        self.assertEqual(results[0].status, DiagnosticStatus.WARNING)
        self.assertIn("not a regular file", results[0].explanation)
        path_open.assert_not_called()
        os_open.assert_not_called()

    def test_symbolic_link_is_rejected_before_opening(self) -> None:
        symlink_stat = os.stat_result(
            (stat.S_IFLNK | 0o777, 0, 0, 1, 0, 0, 0, 0, 0, 0)
        )
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "linked.toml"
            with (
                patch(
                    "fermah_preflight.diagnostics.config_audit.Path.lstat",
                    return_value=symlink_stat,
                ),
                patch(
                    "fermah_preflight.diagnostics.config_audit.Path.open"
                ) as path_open,
                patch("os.open") as os_open,
            ):
                results = audit_configuration(path)

        self.assertEqual(len(results), 1)
        self.assertEqual(results[0].status, DiagnosticStatus.WARNING)
        self.assertIn("symbolic link", results[0].explanation)
        self.assertIn("target was not read", results[0].explanation)
        path_open.assert_not_called()
        os_open.assert_not_called()

    def test_file_replaced_before_open_is_rejected_without_parsing_replacement(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "config.toml"
            replacement_path = Path(directory) / "replacement.toml"
            path.write_text('[keystore]\nkey_name = "original"\n', encoding="utf-8")
            replacement_path.write_text("[invalid\n", encoding="utf-8")
            real_os_open = os.open

            def replace_before_open(file, flags, *args, **kwargs):
                os.replace(replacement_path, path)
                return real_os_open(file, flags, *args, **kwargs)

            with patch(
                "fermah_preflight.diagnostics.config_audit.os.open",
                side_effect=replace_before_open,
            ):
                results = audit_configuration(path)

        config_file = self.by_id(results, "config.file")
        self.assertEqual(config_file.status, DiagnosticStatus.WARNING)
        self.assertIn("changed before it could be read", config_file.explanation)
        self.assertNotIn("TOML syntax", config_file.title)

    def test_unified_audit_does_not_read_a_symbolic_link_target(self) -> None:
        symlink_stat = os.stat_result(
            (stat.S_IFLNK | 0o777, 0, 0, 1, 0, 0, 0, 0, 0, 0)
        )
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "linked.toml"
            with (
                patch(
                    "fermah_preflight.audit.run_system_inventory",
                    return_value=(),
                ),
                patch(
                    "fermah_preflight.diagnostics.config_audit.Path.lstat",
                    return_value=symlink_stat,
                ),
                patch(
                    "fermah_preflight.diagnostics.config_audit.Path.open"
                ) as path_open,
                patch("os.open") as os_open,
            ):
                results, sections = run_unified_audit(path)

        config_results = sections["configuration_audit"][1]
        security_results = sections["security_audit"][1]
        config_file = self.by_id(config_results, "config.file")
        sensitive = self.by_id(
            security_results,
            "security.sensitive_configuration",
        )
        self.assertEqual(config_file.status, DiagnosticStatus.WARNING)
        self.assertIn("symbolic link", config_file.explanation)
        self.assertEqual(sensitive.status, DiagnosticStatus.WARNING)
        self.assertIn("symbolic link", sensitive.explanation)
        self.assertTrue(results)
        path_open.assert_not_called()
        os_open.assert_not_called()

    def test_permission_error_is_reported_without_reading_contents(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "private.toml"
            path.write_text("", encoding="utf-8")
            with patch(
                "fermah_preflight.diagnostics.config_audit.os.open",
                side_effect=PermissionError(),
            ):
                results = audit_configuration(path)

        self.assertEqual(len(results), 1)
        self.assertEqual(results[0].status, DiagnosticStatus.WARNING)
        self.assertIn("access was denied", results[0].explanation)

    def test_wrong_documented_field_types_and_nonpositive_values_fail(self) -> None:
        _, results = self.audit_text(
            """
prover_node_machine = "wrong"

[keystore]
key_name = 42

[hardware]
cpu_cores = 0
ram_gb = -16

[zksync]
root_path = 10
storage_bucket = true

[zksync.CP]
num_workers = 0
max_gpu_vram_allocation = -1

[telemetry]
interval = 0
layers = 42
mode = 12

[telemetry.export]
endpoint = 99
"""
        )

        structural = self.by_id(results, "config.structure")
        hardware = self.by_id(results, "config.hardware")
        telemetry = self.by_id(results, "config.telemetry")
        self.assertEqual(structural.status, DiagnosticStatus.FAIL)
        self.assertEqual(hardware.status, DiagnosticStatus.FAIL)
        self.assertEqual(telemetry.status, DiagnosticStatus.FAIL)
        errors = " ".join(
            structural.evidence + hardware.evidence + telemetry.evidence
        )
        self.assertIn("prover_node_machine: expected a TOML table", errors)
        self.assertIn("num_workers", errors)
        self.assertIn("max_gpu_vram_allocation", errors)
        self.assertIn("telemetry.interval", errors)
        self.assertNotIn("ram_gb = -16", errors)

    def test_optional_fields_and_unknown_fields_are_not_rejected(self) -> None:
        _, results = self.audit_text(
            """
[custom_extension]
vendor_specific_field = "ignored"
"""
        )

        self.assertTrue(all(result.status is DiagnosticStatus.PASS for result in results))
        structure = self.by_id(results, "config.structure")
        self.assertIn("Unknown fields are not rejected", " ".join(structure.evidence))
        hardware = self.by_id(results, "config.hardware")
        self.assertIn("optional", " ".join(hardware.evidence))

    def test_documented_telemetry_mode_shapes_are_accepted(self) -> None:
        mode_configs = (
            '[telemetry]\nmode = "otlp"\n',
            '[telemetry]\nmode = ["metrics", "traces"]\n',
            "[telemetry.mode]\nmetrics = true\ntraces = true\n",
        )
        for config in mode_configs:
            with self.subTest(config=config):
                _, results = self.audit_text(config)
                telemetry = self.by_id(results, "config.telemetry")
                self.assertEqual(telemetry.status, DiagnosticStatus.PASS)
                self.assertIn(
                    "different mode representations",
                    " ".join(telemetry.evidence),
                )

    def test_empty_telemetry_mode_list_and_table_fail_validation(self) -> None:
        mode_configs = (
            "[telemetry]\nmode = []\n",
            "[telemetry]\nmode = {}\n",
        )
        for config in mode_configs:
            with self.subTest(config=config):
                _, results = self.audit_text(config)
                telemetry = self.by_id(results, "config.telemetry")
                self.assertEqual(telemetry.status, DiagnosticStatus.FAIL)
                self.assertIn("telemetry.mode", " ".join(telemetry.evidence))

    def test_nonempty_telemetry_layer_list_and_table_are_accepted(self) -> None:
        configs = (
            '[telemetry]\nlayers = ["metrics"]\n',
            "[telemetry.layers]\nmetrics = true\n",
        )
        for config in configs:
            with self.subTest(config=config):
                _, results = self.audit_text(config)
                telemetry = self.by_id(results, "config.telemetry")
                self.assertEqual(telemetry.status, DiagnosticStatus.PASS)

    def test_empty_telemetry_layer_list_and_table_fail_validation(self) -> None:
        configs = (
            "[telemetry]\nlayers = []\n",
            "[telemetry]\nlayers = {}\n",
        )
        for config in configs:
            with self.subTest(config=config):
                _, results = self.audit_text(config)
                telemetry = self.by_id(results, "config.telemetry")
                self.assertEqual(telemetry.status, DiagnosticStatus.FAIL)
                self.assertIn(
                    "telemetry.layers",
                    " ".join(telemetry.evidence),
                )

    def test_logs_are_reported_with_documentation_recommendation(self) -> None:
        _, results = self.audit_text(
            '[telemetry]\nlayers = ["metrics", "traces", "logs"]\n'
        )
        telemetry = self.by_id(results, "config.telemetry")

        self.assertEqual(telemetry.status, DiagnosticStatus.WARNING)
        self.assertIn("Logs inclusion: detected", " ".join(telemetry.evidence))
        self.assertIn("without logs", " ".join(telemetry.evidence))
        self.assertTrue(telemetry.remediation)

    def test_sensitive_values_are_counted_but_never_disclosed(self) -> None:
        secrets = (
            "synthetic-private-value",
            "synthetic-password-value",
            "synthetic-token-value",
        )
        _, results = self.audit_text(
            """
[keystore]
key_name = "safe-alias"
private_key = "synthetic-private-value"
password = "synthetic-password-value"
key = "synthetic-raw-key-value"

[extra.nested]
access_token = "synthetic-token-value"
refresh_token = ""
"""
        )
        privacy = self.by_id(results, "config.privacy")
        output = " ".join(
            evidence
            for result in results
            for evidence in result.evidence
        )

        self.assertEqual(privacy.status, DiagnosticStatus.PASS)
        privacy_evidence = " ".join(privacy.evidence)
        self.assertIn("Sensitive values present: 4", privacy_evidence)
        self.assertIn("empty sensitive fields: 1", privacy_evidence)
        for secret in (*secrets, "synthetic-raw-key-value"):
            self.assertNotIn(secret, output)
        self.assertNotIn("private_key", output)
        self.assertNotIn("access_token", output)

    def test_default_path_is_under_home_config_directory(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            with patch(
                "fermah_preflight.diagnostics.config_audit.Path.home",
                return_value=Path(directory),
            ):
                path = default_config_path()

        self.assertEqual(
            path,
            Path(directory) / ".fermah" / "config" / "prover-node-config.toml",
        )

    def test_python_310_tomli_fallback_is_selected_if_tomllib_is_unavailable(self) -> None:
        fallback = ModuleType("tomli")
        with patch(
            "fermah_preflight.diagnostics.config_audit.importlib.import_module",
            side_effect=[
                ModuleNotFoundError("no tomllib", name="tomllib"),
                fallback,
            ],
        ) as importer:
            parser = _get_toml_parser()

        self.assertIs(parser, fallback)
        self.assertEqual(
            [call.args[0] for call in importer.call_args_list],
            ["tomllib", "tomli"],
        )

    def test_missing_tomli_fallback_is_reported_as_unsupported(self) -> None:
        with patch(
            "fermah_preflight.diagnostics.config_audit.importlib.import_module",
            side_effect=[
                ModuleNotFoundError("no tomllib", name="tomllib"),
                ModuleNotFoundError("no tomli", name="tomli"),
            ],
        ):
            with tempfile.TemporaryDirectory() as directory:
                results = audit_configuration(Path(directory) / "config.toml")

        self.assertEqual(len(results), 1)
        self.assertEqual(results[0].status, DiagnosticStatus.UNSUPPORTED)
        self.assertIn("TOML parsing is unavailable", results[0].explanation)


if __name__ == "__main__":
    unittest.main()
