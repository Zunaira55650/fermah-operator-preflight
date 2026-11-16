import os
import stat
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fermah_preflight.diagnostics import DiagnosticStatus, audit_local_security
from fermah_preflight.diagnostics import security_audit


class LocalSecurityAuditTests(unittest.TestCase):
    @staticmethod
    def by_id(results, check_id: str):
        return next(result for result in results if result.check_id == check_id)

    @staticmethod
    def fake_stat(mode: int) -> os.stat_result:
        return os.stat_result(
            (stat.S_IFREG | mode, 0, 0, 1, 1234, 5678, 0, 0, 0, 0)
        )

    def test_sensitive_values_are_summarized_without_disclosure(self) -> None:
        markers = (
            "synthetic-security-password",
            "synthetic-security-token",
            "synthetic-secret-path-marker",
        )
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "config.toml"
            path.write_text(
                f"""
password = "{markers[0]}"

[extra.nested]
access_token = "{markers[1]}"
private_key_path = "{markers[2]}"
empty_token = ""
""",
                encoding="utf-8",
            )
            with patch(
                "fermah_preflight.diagnostics.security_audit.platform.system",
                return_value="Linux",
            ), patch(
                "fermah_preflight.diagnostics.security_audit._lstat",
                return_value=(self.fake_stat(0o600), None, False),
            ):
                results = audit_local_security(path)

        sensitive = self.by_id(results, "security.sensitive_configuration")
        rendered = " ".join(
            part for result in results for part in result.evidence
        )
        self.assertEqual(sensitive.status, DiagnosticStatus.PASS)
        self.assertIn("Sensitive values present: 3", rendered)
        self.assertIn("empty sensitive fields: 1", rendered)
        for marker in markers:
            self.assertNotIn(marker, rendered)
        self.assertNotIn("access_token", rendered)
        self.assertNotIn("private_key_path", rendered)

    def test_missing_file_is_unavailable_and_not_created(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "missing.toml"
            results = audit_local_security(path)

            self.assertFalse(path.exists())

        sensitive = self.by_id(results, "security.sensitive_configuration")
        self.assertEqual(sensitive.status, DiagnosticStatus.WARNING)
        self.assertIn("no configuration file was found", sensitive.explanation)
        self.assertNotIn("TOML", sensitive.explanation)
        self.assertIn("unavailable", " ".join(sensitive.evidence))

    def test_permission_error_is_reported_without_reading_contents(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "config.toml"
            with patch(
                "fermah_preflight.diagnostics.security_audit._lstat",
                return_value=(None, "permission denied", False),
            ):
                results = audit_local_security(path)

        sensitive = self.by_id(results, "security.sensitive_configuration")
        permissions = self.by_id(results, "security.file_permissions")
        self.assertEqual(sensitive.status, DiagnosticStatus.WARNING)
        self.assertIn("access to the configuration file was denied", sensitive.explanation)
        self.assertIn("permission denied", " ".join(sensitive.evidence))
        self.assertIn("unavailable", " ".join(permissions.evidence))

    def test_unreadable_or_invalid_toml_has_unavailable_sensitive_state(self) -> None:
        marker = "synthetic-security-invalid-toml"
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "config.toml"
            path.write_text(f'password = "{marker}"\n[invalid\n', encoding="utf-8")
            invalid_results = audit_local_security(path)

            with patch(
                "fermah_preflight.diagnostics.config_audit.os.open",
                side_effect=PermissionError(),
            ):
                unreadable_results = audit_local_security(path)

        invalid_sensitive = self.by_id(
            invalid_results,
            "security.sensitive_configuration",
        )
        unreadable_sensitive = self.by_id(
            unreadable_results,
            "security.sensitive_configuration",
        )
        self.assertEqual(invalid_sensitive.status, DiagnosticStatus.WARNING)
        self.assertEqual(unreadable_sensitive.status, DiagnosticStatus.WARNING)
        self.assertIn("invalid TOML", invalid_sensitive.explanation)
        self.assertIn("could not be read because access was denied", unreadable_sensitive.explanation)
        self.assertIn("unavailable", " ".join(invalid_sensitive.evidence))
        self.assertIn("unavailable", " ".join(unreadable_sensitive.evidence))
        self.assertNotIn(
            marker,
            " ".join(
                item
                for result in invalid_results + unreadable_results
                for item in result.evidence
            ),
        )

    def test_group_and_other_permissions_are_reported_as_warning(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "config.toml"
            path.write_text("", encoding="utf-8")
            with patch(
                "fermah_preflight.diagnostics.security_audit.platform.system",
                return_value="Linux",
            ), patch(
                "fermah_preflight.diagnostics.security_audit._lstat",
                return_value=(self.fake_stat(0o640), None, False),
            ):
                results = audit_local_security(path)

        permissions = self.by_id(results, "security.file_permissions")
        evidence = " ".join(permissions.evidence)
        self.assertEqual(permissions.status, DiagnosticStatus.WARNING)
        self.assertIn("POSIX mode: 0o640", evidence)
        self.assertIn("Owner UID: 1234; group GID: 5678", evidence)
        self.assertIn("Group or other access: detected", evidence)
        self.assertIn("World-writable: not detected", evidence)

    def test_world_writable_file_is_flagged(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "config.toml"
            path.write_text("", encoding="utf-8")
            with patch(
                "fermah_preflight.diagnostics.security_audit.platform.system",
                return_value="Linux",
            ), patch(
                "fermah_preflight.diagnostics.security_audit._lstat",
                return_value=(self.fake_stat(0o666), None, False),
            ):
                results = audit_local_security(path)

        permissions = self.by_id(results, "security.file_permissions")
        self.assertEqual(permissions.status, DiagnosticStatus.WARNING)
        self.assertIn("World-writable: yes", " ".join(permissions.evidence))

    def test_owner_only_permissions_are_not_a_security_claim(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "config.toml"
            path.write_text("", encoding="utf-8")
            with patch(
                "fermah_preflight.diagnostics.security_audit.platform.system",
                return_value="Linux",
            ), patch(
                "fermah_preflight.diagnostics.security_audit._lstat",
                return_value=(self.fake_stat(0o600), None, False),
            ):
                results = audit_local_security(path)

        permissions = self.by_id(results, "security.file_permissions")
        self.assertEqual(permissions.status, DiagnosticStatus.PASS)
        self.assertIn("does not establish", permissions.explanation)

    def test_symlink_is_not_followed_or_parsed(self) -> None:
        symlink_stat = os.stat_result(
            (stat.S_IFLNK | 0o777, 0, 0, 1, 1234, 5678, 0, 0, 0, 0)
        )
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "linked.toml"
            with patch(
                "fermah_preflight.diagnostics.security_audit.platform.system",
                return_value="Linux",
            ), patch(
                "fermah_preflight.diagnostics.security_audit._lstat",
                return_value=(symlink_stat, None, True),
            ), patch(
                "fermah_preflight.diagnostics.security_audit.audit_configuration"
            ) as audit:
                results = audit_local_security(path)

        audit.assert_not_called()
        sensitive = self.by_id(results, "security.sensitive_configuration")
        permissions = self.by_id(results, "security.file_permissions")
        self.assertEqual(sensitive.status, DiagnosticStatus.WARNING)
        self.assertIn("symbolic link", sensitive.evidence[0])
        self.assertIn("target was not followed", permissions.explanation)

    def test_unknown_secret_paths_are_not_followed_even_when_target_exists(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            target = root / "outside-secret-file"
            target.write_text("synthetic-secret-file-content", encoding="utf-8")
            config_directory = root / "nested"
            config_directory.mkdir()
            path = config_directory / "config.toml"
            path.write_text(
                '[custom]\n'
                'private_key_path = "../outside-secret-file"\n'
                'machine_secret_path = "../../missing-secret-file"\n',
                encoding="utf-8",
            )
            with patch(
                "fermah_preflight.diagnostics.security_audit._lstat",
                wraps=security_audit._lstat,
            ) as metadata_check:
                results = audit_local_security(path)

        sensitive = self.by_id(results, "security.sensitive_configuration")
        report_evidence = " ".join(
            item for result in results for item in result.evidence
        )
        self.assertEqual(metadata_check.call_count, 1)
        self.assertEqual(metadata_check.call_args.args[0], path)
        self.assertNotIn("synthetic-secret-file-content", report_evidence)
        self.assertNotIn("outside-secret-file", report_evidence)
        self.assertIn("no referenced secret files", report_evidence)
        self.assertEqual(sensitive.status, DiagnosticStatus.PASS)

    def test_windows_posix_permissions_are_unsupported(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "config.toml"
            path.write_text("", encoding="utf-8")
            with patch(
                "fermah_preflight.diagnostics.security_audit.platform.system",
                return_value="Windows",
            ):
                results = audit_local_security(path)

        permissions = self.by_id(results, "security.file_permissions")
        self.assertEqual(permissions.status, DiagnosticStatus.UNSUPPORTED)
        self.assertIn("Windows ACLs were not inspected", " ".join(permissions.evidence))


if __name__ == "__main__":
    unittest.main()
