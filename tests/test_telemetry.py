import subprocess
import unittest
from unittest.mock import patch

from fermah_preflight.diagnostics import (
    DiagnosticStatus,
    check_docker_otel_collectors,
    check_otel_collector_binaries,
    check_systemd_otel_services,
)
from fermah_preflight.diagnostics.bounded_subprocess import (
    CommandOutputLimitExceeded,
)


def command_result(
    executable: str,
    output: str = "",
    returncode: int = 0,
    stderr: str = "",
) -> subprocess.CompletedProcess[str]:
    return subprocess.CompletedProcess(
        args=[executable],
        returncode=returncode,
        stdout=output,
        stderr=stderr,
    )


class CollectorBinaryTests(unittest.TestCase):
    def test_detects_both_collector_binaries_and_versions(self) -> None:
        with (
            patch(
                "fermah_preflight.diagnostics.telemetry.shutil.which",
                side_effect=["C:\\tools\\otelcol.exe", "C:\\tools\\otelcol-contrib.exe"],
            ),
            patch(
                "fermah_preflight.diagnostics.telemetry.bounded_subprocess.run",
                side_effect=[
                    command_result("otelcol", "otelcol version 0.121.0\n"),
                    command_result("otelcol-contrib", "otelcol-contrib version v0.122.1\n"),
                ],
            ) as run,
        ):
            result = check_otel_collector_binaries()

        self.assertEqual(result.status, DiagnosticStatus.PASS)
        self.assertIn("otelcol version: 0.121.0.", result.evidence)
        self.assertIn("otelcol-contrib version: 0.122.1.", result.evidence)
        for call in run.call_args_list:
            self.assertFalse(call.kwargs["shell"])
            self.assertEqual(call.kwargs["timeout"], 8)
            self.assertEqual(call.args[0][-1], "--version")

    def test_missing_binaries_are_unavailable_not_command_failures(self) -> None:
        with (
            patch("fermah_preflight.diagnostics.telemetry.shutil.which", return_value=None),
            patch("fermah_preflight.diagnostics.telemetry.bounded_subprocess.run") as run,
        ):
            result = check_otel_collector_binaries()

        self.assertEqual(result.status, DiagnosticStatus.WARNING)
        self.assertEqual(
            result.evidence,
            (
                "otelcol: unavailable (executable not found).",
                "otelcol-contrib: unavailable (executable not found).",
            ),
        )
        run.assert_not_called()

    def test_malformed_version_output_is_distinguished(self) -> None:
        with (
            patch(
                "fermah_preflight.diagnostics.telemetry.shutil.which",
                return_value="otelcol",
            ),
            patch(
                "fermah_preflight.diagnostics.telemetry.bounded_subprocess.run",
                return_value=command_result("otelcol", "Collector build snapshot"),
            ),
        ):
            result = check_otel_collector_binaries()

        self.assertEqual(result.status, DiagnosticStatus.WARNING)
        self.assertIn("version output was malformed", result.evidence[0])

    def test_failed_version_commands_and_timeouts_are_reported_safely(self) -> None:
        scenarios = (
            (
                command_result("otelcol", returncode=7, stderr="private endpoint token"),
                "version query failed (exit code 7)",
            ),
            (
                subprocess.TimeoutExpired("otelcol", timeout=8),
                "version query timed out",
            ),
        )
        for outcome, expected in scenarios:
            with self.subTest(expected=expected):
                with (
                    patch(
                        "fermah_preflight.diagnostics.telemetry.shutil.which",
                        return_value="otelcol",
                    ),
                    patch(
                        "fermah_preflight.diagnostics.telemetry.bounded_subprocess.run",
                        side_effect=[outcome, outcome],
                    ),
                ):
                    result = check_otel_collector_binaries()

                self.assertEqual(result.status, DiagnosticStatus.WARNING)
                self.assertIn(expected, result.evidence[0])
                self.assertNotIn("private endpoint token", " ".join(result.evidence))

    def test_oversized_collector_output_is_reported_as_unavailable(self) -> None:
        with (
            patch(
                "fermah_preflight.diagnostics.telemetry.shutil.which",
                side_effect=["otelcol", "otelcol-contrib"],
            ),
            patch(
                "fermah_preflight.diagnostics.telemetry.bounded_subprocess.run",
                side_effect=CommandOutputLimitExceeded(),
            ),
        ):
            result = check_otel_collector_binaries()

        self.assertEqual(result.status, DiagnosticStatus.WARNING)
        self.assertTrue(
            all("safety limit" in evidence for evidence in result.evidence)
        )


class SystemdCollectorServiceTests(unittest.TestCase):
    def test_lists_matching_active_and_inactive_services_only(self) -> None:
        listing = (
            "otelcol.service loaded active running Collector service\n"
            "opentelemetry-collector.service loaded inactive dead Collector service\n"
            "other.service loaded active running unrelated service\n"
        )
        with (
            patch("fermah_preflight.diagnostics.telemetry.platform.system", return_value="Linux"),
            patch(
                "fermah_preflight.diagnostics.telemetry.shutil.which",
                return_value="/usr/bin/systemctl",
            ),
            patch(
                "fermah_preflight.diagnostics.telemetry.bounded_subprocess.run",
                return_value=command_result("systemctl", listing),
            ) as run,
        ):
            result = check_systemd_otel_services()

        self.assertEqual(result.status, DiagnosticStatus.PASS)
        self.assertIn("Service: otelcol.service; active state: active.", result.evidence)
        self.assertIn(
            "Service: opentelemetry-collector.service; active state: inactive.",
            result.evidence,
        )
        self.assertNotIn("other.service", " ".join(result.evidence))
        self.assertNotIn("Collector service", " ".join(result.evidence))
        self.assertEqual(run.call_args.args[0][1], "list-units")
        self.assertFalse(run.call_args.kwargs["shell"])
        self.assertEqual(run.call_args.kwargs["timeout"], 8)

    def test_service_name_with_endpoint_like_content_is_suppressed(self) -> None:
        with (
            patch("fermah_preflight.diagnostics.telemetry.platform.system", return_value="Linux"),
            patch(
                "fermah_preflight.diagnostics.telemetry.shutil.which",
                return_value="/usr/bin/systemctl",
            ),
            patch(
                "fermah_preflight.diagnostics.telemetry.bounded_subprocess.run",
                return_value=command_result(
                    "systemctl",
                    "otel-private@user:password@host.service loaded active running Sensitive instance\n",
                ),
            ),
        ):
            result = check_systemd_otel_services()

        self.assertEqual(result.status, DiagnosticStatus.WARNING)
        self.assertNotIn("password", " ".join(result.evidence))
        self.assertIn("unsafe characters", " ".join(result.evidence))

    def test_systemd_unavailable_is_unsupported(self) -> None:
        with (
            patch("fermah_preflight.diagnostics.telemetry.platform.system", return_value="Linux"),
            patch("fermah_preflight.diagnostics.telemetry.shutil.which", return_value=None),
            patch("fermah_preflight.diagnostics.telemetry.bounded_subprocess.run") as run,
        ):
            result = check_systemd_otel_services()

        self.assertEqual(result.status, DiagnosticStatus.UNSUPPORTED)
        self.assertIn("systemctl is unavailable", result.explanation)
        run.assert_not_called()

    def test_unavailable_systemd_manager_is_unsupported(self) -> None:
        with (
            patch("fermah_preflight.diagnostics.telemetry.platform.system", return_value="Linux"),
            patch(
                "fermah_preflight.diagnostics.telemetry.shutil.which",
                return_value="/usr/bin/systemctl",
            ),
            patch(
                "fermah_preflight.diagnostics.telemetry.bounded_subprocess.run",
                return_value=command_result(
                    "systemctl",
                    returncode=1,
                    stderr="System has not been booted with systemd as init system",
                ),
            ),
        ):
            result = check_systemd_otel_services()

        self.assertEqual(result.status, DiagnosticStatus.UNSUPPORTED)
        self.assertIn("manager is unavailable", result.explanation)
        self.assertNotIn("booted", " ".join(result.evidence))

    def test_windows_does_not_attempt_systemd_commands(self) -> None:
        with (
            patch("fermah_preflight.diagnostics.telemetry.platform.system", return_value="Windows"),
            patch("fermah_preflight.diagnostics.telemetry.shutil.which") as which,
            patch("fermah_preflight.diagnostics.telemetry.bounded_subprocess.run") as run,
        ):
            result = check_systemd_otel_services()

        self.assertEqual(result.status, DiagnosticStatus.UNSUPPORTED)
        self.assertIn("was not queried", result.evidence[0])
        which.assert_not_called()
        run.assert_not_called()

    def test_systemd_timeout_and_command_failure_remain_uncertain(self) -> None:
        outcomes = (
            subprocess.TimeoutExpired("systemctl", timeout=8),
            command_result(
                "systemctl",
                returncode=5,
                stderr="credential-bearing error detail",
            ),
        )
        for outcome in outcomes:
            with self.subTest(outcome=type(outcome).__name__):
                with (
                    patch("fermah_preflight.diagnostics.telemetry.platform.system", return_value="Linux"),
                    patch(
                        "fermah_preflight.diagnostics.telemetry.shutil.which",
                        return_value="/usr/bin/systemctl",
                    ),
                    patch(
                        "fermah_preflight.diagnostics.telemetry.bounded_subprocess.run",
                        side_effect=[outcome],
                    ),
                ):
                    result = check_systemd_otel_services()

                self.assertEqual(result.status, DiagnosticStatus.WARNING)
                self.assertIn("uncertain", result.explanation)
                self.assertNotIn("credential-bearing", " ".join(result.evidence))

    def test_unrecognized_service_state_is_reported_as_unknown(self) -> None:
        with (
            patch("fermah_preflight.diagnostics.telemetry.platform.system", return_value="Linux"),
            patch(
                "fermah_preflight.diagnostics.telemetry.shutil.which",
                return_value="/usr/bin/systemctl",
            ),
            patch(
                "fermah_preflight.diagnostics.telemetry.bounded_subprocess.run",
                return_value=command_result(
                    "systemctl",
                    "otelcol.service loaded credential-value running Collector\n",
                ),
            ),
        ):
            result = check_systemd_otel_services()

        self.assertEqual(result.status, DiagnosticStatus.WARNING)
        self.assertIn("active state: unknown", " ".join(result.evidence))
        self.assertNotIn("credential-value", " ".join(result.evidence))


class DockerCollectorInventoryTests(unittest.TestCase):
    def test_detects_collector_images_without_displaying_image_metadata(self) -> None:
        images = (
            "private.registry.example:5000/otel/opentelemetry-collector-contrib:0.122.1\n"
            "otel/opentelemetry-collector:latest\n"
            "nginx:latest\n"
        )
        with (
            patch(
                "fermah_preflight.diagnostics.telemetry.shutil.which",
                return_value="docker",
            ),
            patch(
                "fermah_preflight.diagnostics.telemetry.bounded_subprocess.run",
                return_value=command_result("docker", images),
            ) as run,
        ):
            result = check_docker_otel_collectors()

        self.assertEqual(result.status, DiagnosticStatus.PASS)
        self.assertIn("positively identified: 2", result.evidence[0])
        output = " ".join(result.evidence)
        self.assertNotIn("private.registry", output)
        self.assertNotIn("opentelemetry-collector-contrib", output)
        self.assertEqual(
            run.call_args.args[0][1:],
            ["ps", "--no-trunc", "--format", "{{.Image}}"],
        )
        self.assertFalse(run.call_args.kwargs["shell"])
        self.assertEqual(run.call_args.kwargs["timeout"], 8)

    def test_missing_docker_leaves_container_state_unknown(self) -> None:
        with (
            patch("fermah_preflight.diagnostics.telemetry.shutil.which", return_value=None),
            patch("fermah_preflight.diagnostics.telemetry.bounded_subprocess.run") as run,
        ):
            result = check_docker_otel_collectors()

        self.assertEqual(result.status, DiagnosticStatus.WARNING)
        self.assertIn("state are unknown", result.explanation)
        run.assert_not_called()

    def test_custom_image_match_is_uncertain_not_proof_of_absence(self) -> None:
        with (
            patch("fermah_preflight.diagnostics.telemetry.shutil.which", return_value="docker"),
            patch(
                "fermah_preflight.diagnostics.telemetry.bounded_subprocess.run",
                return_value=command_result("docker", "internal/collector-custom:latest\n"),
            ),
        ):
            result = check_docker_otel_collectors()

        self.assertEqual(result.status, DiagnosticStatus.WARNING)
        self.assertIn("not be identifiable", " ".join(result.evidence))

    def test_docker_query_failure_and_timeout_are_reported(self) -> None:
        outcomes = (
            command_result("docker", returncode=1, stderr="private endpoint token"),
            subprocess.TimeoutExpired("docker", timeout=8),
        )
        for outcome in outcomes:
            with self.subTest(outcome=type(outcome).__name__):
                with (
                    patch("fermah_preflight.diagnostics.telemetry.shutil.which", return_value="docker"),
                    patch(
                        "fermah_preflight.diagnostics.telemetry.bounded_subprocess.run",
                        side_effect=[outcome],
                    ),
                ):
                    result = check_docker_otel_collectors()

                self.assertEqual(result.status, DiagnosticStatus.WARNING)
                self.assertIn("state is unknown", result.explanation)
                self.assertNotIn("private endpoint token", " ".join(result.evidence))


if __name__ == "__main__":
    unittest.main()
