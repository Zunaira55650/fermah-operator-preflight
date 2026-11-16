import unittest
from unittest.mock import patch

from fermah_preflight.diagnostics import (
    DiagnosticResult,
    DiagnosticRunner,
    DiagnosticStatus,
    check_operating_system,
    check_python_runtime_version,
    check_system_architecture,
)


class DiagnosticResultTests(unittest.TestCase):
    def make_result(self, **overrides: object) -> DiagnosticResult:
        values: dict[str, object] = {
            "check_id": "test.example",
            "category": "test",
            "title": "Example check",
            "status": DiagnosticStatus.PASS,
            "explanation": "The check completed.",
            "evidence": ("Observed test value.",),
        }
        values.update(overrides)
        return DiagnosticResult(**values)  # type: ignore[arg-type]

    def test_result_exposes_all_diagnostic_fields(self) -> None:
        result = DiagnosticResult(
            check_id="runtime.example",
            category="runtime",
            title="Example",
            status=DiagnosticStatus.WARNING,
            explanation="Needs attention.",
            evidence=("Observed version: 1.2.3",),
            remediation="Review runtime compatibility.",
        )

        self.assertEqual(result.check_id, "runtime.example")
        self.assertEqual(result.category, "runtime")
        self.assertEqual(result.status, DiagnosticStatus.WARNING)
        self.assertEqual(result.evidence, ("Observed version: 1.2.3",))
        self.assertEqual(result.remediation, "Review runtime compatibility.")

    def test_result_is_immutable(self) -> None:
        result = self.make_result()
        with self.assertRaises(AttributeError):
            result.title = "Changed"  # type: ignore[misc]

    def test_required_text_fields_must_not_be_empty(self) -> None:
        for field in ("check_id", "category", "title", "explanation"):
            with self.subTest(field=field):
                with self.assertRaises(ValueError):
                    self.make_result(**{field: " "})

    def test_status_and_evidence_types_are_validated(self) -> None:
        with self.assertRaises(TypeError):
            self.make_result(status="PASS")
        with self.assertRaises(ValueError):
            self.make_result(evidence=["mutable evidence"])
        with self.assertRaises(ValueError):
            self.make_result(evidence=("",))

    def test_remediation_is_optional_but_cannot_be_blank(self) -> None:
        self.assertIsNone(self.make_result().remediation)
        with self.assertRaises(ValueError):
            self.make_result(remediation=" ")


class DiagnosticRunnerTests(unittest.TestCase):
    def make_result(self, check_id: str) -> DiagnosticResult:
        return DiagnosticResult(
            check_id=check_id,
            category="test",
            title=check_id,
            status=DiagnosticStatus.PASS,
            explanation="Check completed.",
        )

    def test_runs_registered_checks_in_order_and_collects_results(self) -> None:
        runner = DiagnosticRunner()
        runner.register("test.first", lambda: self.make_result("test.first"))
        runner.register("test.second", lambda: self.make_result("test.second"))

        self.assertEqual(
            tuple(result.check_id for result in runner.run()),
            ("test.first", "test.second"),
        )

    def test_rejects_duplicate_or_blank_check_ids(self) -> None:
        runner = DiagnosticRunner()
        check = lambda: self.make_result("test.one")
        runner.register("test.one", check)

        with self.assertRaises(ValueError):
            runner.register("test.one", check)
        with self.assertRaises(ValueError):
            runner.register(" ", check)

    def test_rejects_a_check_result_with_a_different_id(self) -> None:
        runner = DiagnosticRunner()
        runner.register("test.expected", lambda: self.make_result("test.actual"))

        with self.assertRaisesRegex(ValueError, "returned result"):
            runner.run()

    def test_rejects_a_check_that_returns_the_wrong_type(self) -> None:
        runner = DiagnosticRunner()
        runner.register("test.invalid", lambda: "not a diagnostic result")  # type: ignore[arg-type,return-value]

        with self.assertRaisesRegex(TypeError, "did not return a DiagnosticResult"):
            runner.run()

    def test_does_not_silently_hide_check_errors(self) -> None:
        runner = DiagnosticRunner()

        def broken_check() -> DiagnosticResult:
            raise RuntimeError("diagnostic failed")

        runner.register("test.broken", broken_check)
        with self.assertRaisesRegex(RuntimeError, "diagnostic failed"):
            runner.run()


class OperatingSystemCheckTests(unittest.TestCase):
    def test_linux_is_reported_as_detected_without_asserting_ubuntu(self) -> None:
        with patch(
            "fermah_preflight.diagnostics.checks._read_os_release",
            return_value={"PRETTY_NAME": "Linux distribution"},
        ):
            result = check_operating_system("Linux")

        self.assertEqual(result.status, DiagnosticStatus.PASS)
        self.assertIn("does not assert Ubuntu", result.explanation)
        self.assertIn("Detected operating system: Linux", result.evidence)

    def test_windows_is_unsupported_for_target_diagnostics(self) -> None:
        result = check_operating_system("Windows")

        self.assertEqual(result.status, DiagnosticStatus.UNSUPPORTED)
        self.assertIn("development environment", result.explanation)
        self.assertIn("complete target Ubuntu Prover diagnostics", result.explanation)
        self.assertIsNotNone(result.remediation)

    def test_other_and_unidentified_operating_systems_are_unsupported(self) -> None:
        for system_name in ("Darwin", ""):
            with self.subTest(system_name=system_name):
                result = check_operating_system(system_name)
                self.assertEqual(result.status, DiagnosticStatus.UNSUPPORTED)
                self.assertTrue(result.evidence)


class ArchitectureCheckTests(unittest.TestCase):
    def test_reports_detected_architecture_without_assuming_requirements(self) -> None:
        result = check_system_architecture("test-arch")

        self.assertEqual(result.status, DiagnosticStatus.PASS)
        self.assertEqual(result.evidence, ("Detected architecture: test-arch",))
        self.assertIn("No Fermah-specific architecture", result.explanation)

    def test_unavailable_architecture_is_unsupported(self) -> None:
        result = check_system_architecture("")

        self.assertEqual(result.status, DiagnosticStatus.UNSUPPORTED)
        self.assertIn("could not be detected", result.explanation)


class PythonRuntimeCheckTests(unittest.TestCase):
    def test_reports_injected_version_without_assuming_a_support_range(self) -> None:
        result = check_python_runtime_version((3, 10, 7))

        self.assertEqual(result.status, DiagnosticStatus.PASS)
        self.assertEqual(result.evidence, ("Detected Python version: 3.10.7",))
        self.assertIn("not a compatibility check", result.explanation)

    def test_rejects_invalid_runtime_version(self) -> None:
        for version in ((3, 10), (3, -1, 0), ("3", 10, 0)):
            with self.subTest(version=version):
                result = check_python_runtime_version(version)  # type: ignore[arg-type]
                self.assertEqual(result.status, DiagnosticStatus.UNSUPPORTED)
                self.assertIn("could not be detected", result.explanation)


if __name__ == "__main__":
    unittest.main()
