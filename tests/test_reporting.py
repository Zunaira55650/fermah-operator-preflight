import json
import unittest
from datetime import datetime, timedelta, timezone
from typing import cast

from fermah_preflight.diagnostics import DiagnosticResult, DiagnosticStatus
from fermah_preflight.report import (
    READINESS_EXPLANATION,
    REPORT_SCHEMA_VERSION,
    AuditDiagnosticReport,
    build_report,
    format_json_report,
    format_report,
)


class StructuredReportTests(unittest.TestCase):
    def test_report_has_a_stable_schema_and_utc_timestamp(self) -> None:
        results = (
            DiagnosticResult(
                check_id="runtime.example",
                category="runtime",
                title="Example check",
                status=DiagnosticStatus.PASS,
                explanation="An observed fact, not a compatibility claim.",
                evidence=("Detected an example fact.",),
            ),
            DiagnosticResult(
                check_id="hardware.optional",
                category="hardware",
                title="Optional inventory",
                status=DiagnosticStatus.UNSUPPORTED,
                explanation="This check is not supported on the host.",
                evidence=("Value unavailable.",),
                remediation="Run on a supported platform.",
            ),
        )
        generated_at = datetime(
            2026,
            11,
            15,
            12,
            0,
            tzinfo=timezone(timedelta(hours=5, minutes=30)),
        )

        report = json.loads(
            format_json_report(
                "scan",
                results,
                generated_at=generated_at,
            )
        )

        self.assertEqual(report["schema_version"], REPORT_SCHEMA_VERSION)
        self.assertEqual(report["command"], "scan")
        self.assertEqual(report["generated_at"], "2026-11-15T06:30:00Z")
        self.assertEqual(report["summary"]["total_checks"], 2)
        self.assertEqual(
            report["summary"]["status_counts"],
            {"PASS": 1, "WARNING": 0, "FAIL": 0, "UNSUPPORTED": 1},
        )
        self.assertEqual(report["summary"]["readiness"]["status"], "NOT_ASSESSED")
        self.assertEqual(
            report["summary"]["readiness"]["explanation"],
            READINESS_EXPLANATION,
        )
        self.assertEqual(
            set(report["checks"][0]),
            {
                "check_id",
                "category",
                "title",
                "status",
                "explanation",
                "evidence",
                "remediation",
            },
        )
        self.assertIsNone(report["checks"][0]["remediation"])
        self.assertEqual(report["checks"][1]["status"], "UNSUPPORTED")
        self.assertEqual(report["checks"][1]["evidence"], ["Value unavailable."])

    def test_schema_is_consistent_for_scan_and_config_check_reports(self) -> None:
        result = DiagnosticResult(
            check_id="config.file",
            category="configuration",
            title="Configuration file",
            status=DiagnosticStatus.WARNING,
            explanation="The file is unavailable.",
            evidence=("No file was created.",),
        )

        scan_report = build_report("scan", (result,))
        config_report = build_report("config-check", (result,))
        security_report = build_report("security-check", (result,))

        self.assertEqual(set(scan_report), set(config_report))
        self.assertEqual(set(config_report), set(security_report))
        self.assertEqual(
            set(scan_report["checks"][0]),
            set(config_report["checks"][0]),
        )
        self.assertEqual(scan_report["checks"][0]["status"], "WARNING")
        self.assertEqual(config_report["checks"][0]["status"], "WARNING")
        self.assertEqual(security_report["command"], "security-check")

    def test_audit_adds_sections_without_changing_shared_check_schema(self) -> None:
        system_result = DiagnosticResult(
            check_id="platform.example",
            category="platform",
            title="Example system check",
            status=DiagnosticStatus.UNSUPPORTED,
            explanation="The platform is unsupported.",
            evidence=("No value was substituted.",),
        )
        config_result = DiagnosticResult(
            check_id="config.file",
            category="configuration",
            title="Configuration file",
            status=DiagnosticStatus.WARNING,
            explanation="The file is unavailable.",
            evidence=("No file was created.",),
        )

        audit_report = cast(
            AuditDiagnosticReport,
            build_report(
                "audit",
                (system_result, config_result),
                sections={
                    "system_inventory": ("System inventory", (system_result,)),
                    "configuration_audit": ("Configuration audit", (config_result,)),
                },
            ),
        )
        scan_report = build_report("scan", (system_result,))

        self.assertEqual(
            set(audit_report),
            set(scan_report) | {"sections"},
        )
        self.assertEqual(
            audit_report["checks"][0],
            audit_report["sections"]["system_inventory"]["checks"][0],
        )
        self.assertEqual(
            audit_report["sections"]["system_inventory"]["summary"],
            {
                "total_checks": 1,
                "status_counts": {
                    "PASS": 0,
                    "WARNING": 0,
                    "FAIL": 0,
                    "UNSUPPORTED": 1,
                },
            },
        )
        self.assertEqual(
            audit_report["summary"]["readiness"]["status"],
            "NOT_ASSESSED",
        )
        text_report = format_report(
            (system_result, config_result),
            title="unified operator audit",
            sections={
                "system_inventory": ("System inventory", (system_result,)),
                "configuration_audit": ("Configuration audit", (config_result,)),
            },
        )
        self.assertIn("System inventory", text_report)
        self.assertIn("Configuration audit", text_report)
        self.assertEqual(text_report.count("Section summary:"), 2)

    def test_naive_timestamp_is_rejected(self) -> None:
        with self.assertRaisesRegex(ValueError, "timezone-aware"):
            build_report(
                "scan",
                (),
                generated_at=datetime(2026, 11, 15, 12, 0),
            )


if __name__ == "__main__":
    unittest.main()
