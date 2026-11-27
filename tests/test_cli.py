import contextlib
import errno
import io
import json
import platform
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fermah_preflight.api_server import DEFAULT_API_PORT, FrontendAssetsUnavailableError
from fermah_preflight.cli import main
from fermah_preflight.diagnostics import DiagnosticResult, DiagnosticStatus


class CliTests(unittest.TestCase):
    def test_no_arguments_displays_help(self) -> None:
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            result = main([])

        self.assertEqual(result, 0)
        self.assertIn("usage:", output.getvalue())
        self.assertIn("scan", output.getvalue())

    def test_help_option_displays_help(self) -> None:
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            with self.assertRaises(SystemExit) as exit_info:
                main(["--help"])

        self.assertEqual(exit_info.exception.code, 0)
        self.assertIn("usage:", output.getvalue())

    def test_dashboard_command_starts_with_default_or_selected_port(self) -> None:
        for arguments, expected_port in (
            (["dashboard"], DEFAULT_API_PORT),
            (["dashboard", "--port", "9876"], 9876),
        ):
            with self.subTest(arguments=arguments):
                with patch("fermah_preflight.cli.serve_dashboard") as serve_dashboard:
                    self.assertEqual(main(arguments), 0)
                serve_dashboard.assert_called_once_with(expected_port)

    def test_dashboard_reports_missing_packaged_frontend_assets(self) -> None:
        error = io.StringIO()
        with (
            patch(
                "fermah_preflight.cli.serve_dashboard",
                side_effect=FrontendAssetsUnavailableError(),
            ),
            contextlib.redirect_stderr(error),
        ):
            result = main(["dashboard"])

        self.assertEqual(result, 2)
        self.assertIn("packaged frontend assets are missing", error.getvalue())

    def test_dashboard_reports_an_occupied_port_clearly(self) -> None:
        error = io.StringIO()
        with (
            patch(
                "fermah_preflight.cli.serve_dashboard",
                side_effect=OSError(errno.EADDRINUSE, "Address already in use"),
            ),
            contextlib.redirect_stderr(error),
        ):
            result = main(["dashboard", "--port", "9876"])

        self.assertEqual(result, 2)
        self.assertIn("dashboard port 9876 is already in use", error.getvalue())

    def test_existing_serve_command_still_uses_api_only_server(self) -> None:
        with (
            patch("fermah_preflight.cli.serve_api") as serve_api,
            patch("fermah_preflight.cli.serve_dashboard") as serve_dashboard,
        ):
            self.assertEqual(main(["serve"]), 0)

        serve_api.assert_called_once_with(DEFAULT_API_PORT)
        serve_dashboard.assert_not_called()

    def test_scan_reports_actual_host_facts_and_does_not_claim_readiness(self) -> None:
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            result = main(["scan"])

        report = output.getvalue()
        self.assertEqual(result, 0)
        self.assertIn(
            f"Detected operating system: {platform.system()}",
            report,
        )
        self.assertIn(
            f"Detected architecture: {platform.machine()}",
            report,
        )
        version = ".".join(
            str(part)
            for part in (
                sys.version_info.major,
                sys.version_info.minor,
                sys.version_info.micro,
            )
        )
        self.assertIn(f"Detected Python version: {version}", report)
        self.assertIn("CPU inventory", report)
        self.assertIn("Logical CPU cores:", report)
        self.assertIn("Memory inventory", report)
        self.assertIn("Total RAM:", report)
        self.assertIn("Storage inventory", report)
        self.assertIn("Available space:", report)
        self.assertIn("NVIDIA GPU inventory", report)
        self.assertIn("CUDA version information", report)
        self.assertIn("Docker CLI", report)
        self.assertIn("Docker daemon", report)
        self.assertIn("Docker context", report)
        self.assertIn("Docker security options and runtimes", report)
        self.assertIn("NVIDIA Container Toolkit", report)
        self.assertIn("Docker Compose", report)
        self.assertIn("OpenTelemetry Collector tools", report)
        self.assertIn("OpenTelemetry systemd services", report)
        self.assertIn("Docker OpenTelemetry Collector containers", report)
        self.assertIn("Readiness: Not assessed.", report)

    def test_scan_marks_windows_as_unsupported_when_running_on_windows(self) -> None:
        if platform.system().casefold() != "windows":
            self.skipTest("The current host is not Windows.")

        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            main(["scan"])

        report = output.getvalue()
        self.assertIn("[UNSUPPORTED] Operating system", report)
        self.assertIn("Windows is a development environment", report)
        self.assertIn("cannot perform the complete target Ubuntu Prover diagnostics", report)

    def test_config_check_accepts_an_explicit_path_without_running_scan(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "controlled-config.toml"
            output = io.StringIO()
            with patch(
                "fermah_preflight.cli.audit_configuration",
                return_value=(),
            ) as audit:
                with contextlib.redirect_stdout(output):
                    result = main(["config-check", str(path)])

        self.assertEqual(result, 0)
        audit.assert_called_once_with(path)
        self.assertIn("configuration audit", output.getvalue())
        self.assertIn("Summary:", output.getvalue())

    def test_config_check_help_describes_optional_configuration_path(self) -> None:
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            with self.assertRaises(SystemExit) as exit_info:
                main(["config-check", "--help"])

        self.assertEqual(exit_info.exception.code, 0)
        self.assertIn("[path]", output.getvalue())
        normalized_help = "".join(output.getvalue().split())
        self.assertIn("prover-node-config.toml", normalized_help)

    def test_security_check_text_and_json_redact_sensitive_values(self) -> None:
        marker = "synthetic-security-cli-secret"
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "controlled-config.toml"
            path.write_text(
                f'[keystore]\npassword = "{marker}"\n',
                encoding="utf-8",
            )

            text_output = io.StringIO()
            with contextlib.redirect_stdout(text_output):
                text_result = main(["security-check", str(path)])

            json_output = io.StringIO()
            with contextlib.redirect_stdout(json_output):
                json_result = main(
                    ["security-check", str(path), "--format", "json"]
                )

        report = json.loads(json_output.getvalue())
        self.assertEqual(text_result, 0)
        self.assertEqual(json_result, 0)
        self.assertIn("local security audit", text_output.getvalue())
        self.assertEqual(report["command"], "security-check")
        self.assertEqual(
            {check["check_id"] for check in report["checks"]},
            {"security.sensitive_configuration", "security.file_permissions"},
        )
        self.assertNotIn(marker, text_output.getvalue())
        self.assertNotIn(marker, json_output.getvalue())

    def test_security_check_help_describes_optional_configuration_path(self) -> None:
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            with self.assertRaises(SystemExit) as exit_info:
                main(["security-check", "--help"])

        self.assertEqual(exit_info.exception.code, 0)
        self.assertIn("[path]", output.getvalue())
        normalized_help = "".join(output.getvalue().split())
        self.assertIn("prover-node-config.toml", normalized_help)

    def test_scan_json_format_is_valid_and_uses_shared_schema(self) -> None:
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            result = main(["scan", "--format", "json"])

        report = json.loads(output.getvalue())
        self.assertEqual(report["command"], "scan")
        self.assertEqual(report["summary"]["total_checks"], len(report["checks"]))
        self.assertEqual(
            set(report["summary"]["status_counts"]),
            {"PASS", "WARNING", "FAIL", "UNSUPPORTED"},
        )
        self.assertEqual(report["summary"]["readiness"]["status"], "NOT_ASSESSED")
        self.assertTrue(all("remediation" in check for check in report["checks"]))
        self.assertEqual(
            result,
            int(report["summary"]["status_counts"]["FAIL"] > 0),
        )

    def test_audit_combines_all_sections_and_redacts_values_and_endpoints(self) -> None:
        markers = (
            "synthetic-audit-password-marker",
            "synthetic-audit-token-marker",
            "http://127.0.0.1:4317/private-endpoint",
        )
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "controlled-config.toml"
            path.write_text(
                f"""
[keystore]
password = "{markers[0]}"

[extra.nested]
access_token = "{markers[1]}"

[telemetry.export.otlp]
endpoint = "{markers[2]}"
""",
                encoding="utf-8",
            )
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                result = main(
                    ["audit", "--config", str(path), "--format", "json"]
                )

        report = json.loads(output.getvalue())
        self.assertEqual(result, 0)
        self.assertEqual(report["command"], "audit")
        self.assertEqual(
            set(report["sections"]),
            {"system_inventory", "configuration_audit", "security_audit"},
        )
        self.assertGreater(
            report["sections"]["system_inventory"]["summary"]["total_checks"],
            0,
        )
        self.assertGreater(
            report["sections"]["configuration_audit"]["summary"]["total_checks"],
            0,
        )
        self.assertGreater(
            report["sections"]["security_audit"]["summary"]["total_checks"],
            0,
        )
        self.assertEqual(report["summary"]["total_checks"], len(report["checks"]))
        self.assertEqual(report["summary"]["readiness"]["status"], "NOT_ASSESSED")
        for marker in markers:
            self.assertNotIn(marker, output.getvalue())
        for section in report["sections"].values():
            self.assertEqual(
                section["summary"]["total_checks"],
                len(section["checks"]),
            )
            self.assertEqual(
                set(section["summary"]["status_counts"]),
                {"PASS", "WARNING", "FAIL", "UNSUPPORTED"},
            )

    def test_unified_audit_reuses_one_configuration_snapshot(self) -> None:
        from fermah_preflight.diagnostics.config_audit import (
            audit_configuration as parse_configuration,
        )
        from fermah_preflight.audit import run_unified_audit

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "changing-config.toml"
            path.write_text(
                '[keystore]\npassword = "original-secret"\n',
                encoding="utf-8",
            )

            def audit_then_change(config_path):
                results = parse_configuration(config_path)
                path.write_text(
                    '[keystore]\npassword = "replacement-secret"\ntoken = "second-secret"\n',
                    encoding="utf-8",
                )
                return results

            with (
                patch(
                    "fermah_preflight.audit.audit_configuration",
                    side_effect=audit_then_change,
                ) as audit_config,
                patch("fermah_preflight.audit.run_system_inventory", return_value=()),
            ):
                _, sections = run_unified_audit(path)

        audit_config.assert_called_once_with(path)
        config_privacy = next(
            result
            for result in sections["configuration_audit"][1]
            if result.check_id == "config.privacy"
        )
        security_privacy = next(
            result
            for result in sections["security_audit"][1]
            if result.check_id == "security.sensitive_configuration"
        )
        self.assertIn("Sensitive values present: 1", " ".join(config_privacy.evidence))
        self.assertEqual(config_privacy.evidence, security_privacy.evidence)

    def test_audit_missing_config_preserves_system_inventory(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            missing_path = Path(directory) / "missing.toml"
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                result = main(
                    ["audit", "--config", str(missing_path), "--format", "json"]
                )

        report = json.loads(output.getvalue())
        self.assertEqual(result, 0)
        self.assertGreater(
            report["sections"]["system_inventory"]["summary"]["total_checks"],
            0,
        )
        config_checks = report["sections"]["configuration_audit"]["checks"]
        self.assertTrue(
            any("No configuration file was found" in check["explanation"] for check in config_checks)
        )
        self.assertEqual(
            report["sections"]["configuration_audit"]["summary"]["status_counts"]["WARNING"],
            1,
        )

    def test_audit_section_failure_does_not_discard_other_sections(self) -> None:
        output = io.StringIO()
        with patch(
            "fermah_preflight.cli.DiagnosticRunner.run",
            side_effect=RuntimeError("sensitive exception details"),
        ), contextlib.redirect_stdout(output):
            result = main(["audit", "--format", "json"])

        report = json.loads(output.getvalue())
        self.assertEqual(result, 1)
        self.assertEqual(
            report["sections"]["system_inventory"]["checks"][0]["status"],
            "FAIL",
        )
        self.assertIn(
            "RuntimeError",
            report["sections"]["system_inventory"]["checks"][0]["evidence"][0],
        )
        self.assertNotIn("sensitive exception details", output.getvalue())
        self.assertGreater(
            report["sections"]["configuration_audit"]["summary"]["total_checks"],
            0,
        )
        self.assertGreater(
            report["sections"]["security_audit"]["summary"]["total_checks"],
            0,
        )

    def test_audit_output_file_requires_explicit_path_and_is_exclusive(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "config.toml"
            source.write_text("", encoding="utf-8")
            output_path = Path(directory) / "audit.json"
            stdout = io.StringIO()
            stderr = io.StringIO()
            with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
                result = main(
                    [
                        "audit",
                        "--config",
                        str(source),
                        "--format",
                        "json",
                        "--output",
                        str(output_path),
                    ]
                )

            report = json.loads(output_path.read_text(encoding="utf-8"))
            self.assertEqual(stdout.getvalue(), "")
            self.assertIn("Report written to", stderr.getvalue())
            self.assertEqual(report["command"], "audit")

            original = output_path.read_text(encoding="utf-8")
            error = io.StringIO()
            with contextlib.redirect_stderr(error):
                result = main(
                    [
                        "audit",
                        "--config",
                        str(source),
                        "--format",
                        "json",
                        "--output",
                        str(output_path),
                    ]
                )
            self.assertEqual(result, 2)
            self.assertEqual(output_path.read_text(encoding="utf-8"), original)
            self.assertIn("refusing to overwrite", error.getvalue())

    def test_config_check_json_redacts_sensitive_toml_values(self) -> None:
        markers = (
            "synthetic-json-password-marker",
            "synthetic-json-nested-token-marker",
            "synthetic-json-config-value-marker",
        )
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "controlled-config.toml"
            path.write_text(
                f"""
[prover_node_machine]
name = "{markers[2]}"

[keystore]
password = "{markers[0]}"

[extra.nested]
access_token = "{markers[1]}"
""",
                encoding="utf-8",
            )
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                result = main(["config-check", str(path), "--format", "json"])

        report = json.loads(output.getvalue())
        self.assertEqual(result, 0)
        self.assertEqual(report["command"], "config-check")
        for marker in markers:
            self.assertNotIn(marker, output.getvalue())
        self.assertEqual(report["summary"]["total_checks"], len(report["checks"]))
        self.assertEqual(
            {check["status"] for check in report["checks"]},
            {"PASS"},
        )

    def test_scan_output_file_is_created_without_stdout(self) -> None:
        result_item = DiagnosticResult(
            check_id="platform.example",
            category="platform",
            title="Example platform",
            status=DiagnosticStatus.UNSUPPORTED,
            explanation="The platform is unsupported.",
            evidence=("No value was substituted.",),
        )
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "scan-report.json"
            output = io.StringIO()
            error = io.StringIO()
            with patch(
                "fermah_preflight.cli.DiagnosticRunner.run",
                return_value=(result_item,),
            ):
                with contextlib.redirect_stdout(output), contextlib.redirect_stderr(error):
                    result = main(
                        ["scan", "--format", "json", "--output", str(path)]
                    )

            report = json.loads(path.read_text(encoding="utf-8"))

        self.assertEqual(result, 0)
        self.assertEqual(output.getvalue(), "")
        self.assertEqual(report["checks"][0]["status"], "UNSUPPORTED")
        self.assertIn("Report written to", error.getvalue())

    def test_existing_output_file_is_never_overwritten(self) -> None:
        original = "keep-existing-report"
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "controlled.toml"
            source.write_text("", encoding="utf-8")
            output_path = Path(directory) / "existing.json"
            output_path.write_text(original, encoding="utf-8")
            error = io.StringIO()
            with contextlib.redirect_stderr(error):
                result = main(
                    [
                        "config-check",
                        str(source),
                        "--format",
                        "json",
                        "--output",
                        str(output_path),
                    ]
                )

            saved = output_path.read_text(encoding="utf-8")

        self.assertEqual(result, 2)
        self.assertEqual(saved, original)
        self.assertIn("refusing to overwrite", error.getvalue())

    def test_failed_checks_return_one_and_invalid_format_returns_two(self) -> None:
        failed_result = DiagnosticResult(
            check_id="config.structure",
            category="configuration",
            title="Configuration structure",
            status=DiagnosticStatus.FAIL,
            explanation="A known field has an invalid type.",
            evidence=("A field type is invalid.",),
            remediation="Correct the field type.",
        )
        output = io.StringIO()
        with patch(
            "fermah_preflight.cli.audit_configuration",
            return_value=(failed_result,),
        ):
            with contextlib.redirect_stdout(output):
                result = main(["config-check", "--format", "json"])

        self.assertEqual(result, 1)
        with self.assertRaises(SystemExit) as exit_info:
            main(["scan", "--format", "yaml"])
        self.assertEqual(exit_info.exception.code, 2)

    def test_json_serialization_error_is_reported_without_traceback(self) -> None:
        error = io.StringIO()
        with patch(
            "fermah_preflight.cli.audit_configuration",
            return_value=(),
        ), patch(
            "fermah_preflight.cli.format_json_report",
            side_effect=TypeError(),
        ), contextlib.redirect_stderr(error):
            result = main(["config-check", "--format", "json"])

        self.assertEqual(result, 1)
        self.assertIn("could not serialize diagnostic report", error.getvalue())
        self.assertNotIn("Traceback", error.getvalue())


if __name__ == "__main__":
    unittest.main()
