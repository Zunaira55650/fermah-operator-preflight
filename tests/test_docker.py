import subprocess
import unittest
from unittest.mock import patch

from fermah_preflight.diagnostics import (
    DiagnosticStatus,
    check_docker_cli,
    check_docker_compose,
    check_docker_context,
    check_docker_daemon,
    check_docker_security_and_runtimes,
    check_nvidia_container_toolkit,
)
from fermah_preflight.diagnostics.bounded_subprocess import (
    CommandOutputLimitExceeded,
)


def command_result(
    command: str,
    output: str = "",
    returncode: int = 0,
    stderr: str = "",
) -> subprocess.CompletedProcess[str]:
    return subprocess.CompletedProcess(
        args=[command],
        returncode=returncode,
        stdout=output,
        stderr=stderr,
    )


class DockerCliTests(unittest.TestCase):
    def test_detects_docker_cli_and_version(self) -> None:
        with (
            patch("fermah_preflight.diagnostics.docker.platform.system", return_value="Windows"),
            patch(
                "fermah_preflight.diagnostics.docker.bounded_subprocess.run",
                return_value=command_result(
                    "docker",
                    "Docker version 27.4.1, build abc123\n",
                ),
            ) as run,
        ):
            result = check_docker_cli()

        self.assertEqual(result.status, DiagnosticStatus.PASS)
        self.assertIn("Docker CLI version: 27.4.1", result.evidence)
        self.assertIs(run.call_args.kwargs["shell"], False)
        self.assertEqual(run.call_args.kwargs["timeout"], 8)

    def test_missing_or_malformed_docker_cli_is_reported(self) -> None:
        with (
            patch("fermah_preflight.diagnostics.docker.platform.system", return_value="Linux"),
            patch(
                "fermah_preflight.diagnostics.docker.bounded_subprocess.run",
                side_effect=FileNotFoundError(),
            ),
        ):
            missing = check_docker_cli()
        self.assertEqual(missing.status, DiagnosticStatus.WARNING)
        self.assertIn("Docker CLI: unavailable (command not found).", missing.evidence)

        with (
            patch("fermah_preflight.diagnostics.docker.platform.system", return_value="Linux"),
            patch(
                "fermah_preflight.diagnostics.docker.bounded_subprocess.run",
                return_value=command_result("docker", "Docker version unknown"),
            ),
        ):
            malformed = check_docker_cli()
        self.assertEqual(malformed.status, DiagnosticStatus.WARNING)
        self.assertIn("malformed", malformed.evidence[0])

    def test_oversized_docker_output_is_reported_as_unavailable(self) -> None:
        with (
            patch("fermah_preflight.diagnostics.docker.platform.system", return_value="Linux"),
            patch(
                "fermah_preflight.diagnostics.docker.bounded_subprocess.run",
                side_effect=CommandOutputLimitExceeded(),
            ),
        ):
            result = check_docker_cli()

        self.assertEqual(result.status, DiagnosticStatus.WARNING)
        self.assertIn("safety limit", " ".join(result.evidence))


class DockerDaemonTests(unittest.TestCase):
    def test_reports_client_and_server_versions_separately(self) -> None:
        with (
            patch("fermah_preflight.diagnostics.docker.platform.system", return_value="Windows"),
            patch(
                "fermah_preflight.diagnostics.docker.bounded_subprocess.run",
                side_effect=[
                    command_result("docker", "Docker version 27.4.1, build abc123"),
                    command_result("docker", "27.3.0\n"),
                ],
            ) as run,
        ):
            result = check_docker_daemon()

        self.assertEqual(result.status, DiagnosticStatus.PASS)
        self.assertIn("Docker daemon: reachable.", result.evidence)
        self.assertIn("Docker client version: 27.4.1", result.evidence)
        self.assertIn("Docker server version: 27.3.0", result.evidence)
        self.assertEqual(
            run.call_args_list[1].args[0],
            ["docker", "version", "--format", "{{.Server.Version}}"],
        )
        self.assertTrue(all(call.kwargs["shell"] is False for call in run.call_args_list))

    def test_missing_cli_leaves_daemon_and_both_versions_unknown(self) -> None:
        with (
            patch("fermah_preflight.diagnostics.docker.platform.system", return_value="Linux"),
            patch(
                "fermah_preflight.diagnostics.docker.bounded_subprocess.run",
                side_effect=FileNotFoundError(),
            ),
        ):
            result = check_docker_daemon()

        self.assertEqual(result.status, DiagnosticStatus.WARNING)
        self.assertIn(
            "Docker CLI: missing; daemon reachability and versions are unknown.",
            result.evidence,
        )

    def test_permission_denied_is_distinguished_and_endpoint_is_redacted(self) -> None:
        endpoint = "unix:///secret/docker.sock"
        with (
            patch("fermah_preflight.diagnostics.docker.platform.system", return_value="Linux"),
            patch(
                "fermah_preflight.diagnostics.docker.bounded_subprocess.run",
                side_effect=[
                    command_result("docker", "Docker version 27.4.1, build abc"),
                    command_result(
                        "docker",
                        returncode=1,
                        stderr=f"permission denied while connecting to {endpoint}",
                    ),
                ],
            ),
        ):
            result = check_docker_daemon()

        self.assertEqual(result.status, DiagnosticStatus.WARNING)
        self.assertIn("Docker daemon access denied (permission denied)", result.evidence[0])
        self.assertNotIn(endpoint, " ".join(result.evidence))

    def test_daemon_unavailable_and_timeout_are_distinguished(self) -> None:
        with (
            patch("fermah_preflight.diagnostics.docker.platform.system", return_value="Linux"),
            patch(
                "fermah_preflight.diagnostics.docker.bounded_subprocess.run",
                side_effect=[
                    command_result("docker", "Docker version 27.4.1"),
                    command_result(
                        "docker",
                        returncode=1,
                        stderr="Cannot connect to the Docker daemon at tcp://private-host:2376",
                    ),
                ],
            ),
        ):
            unavailable = check_docker_daemon()
        self.assertIn("Docker daemon unavailable", unavailable.evidence[0])
        self.assertNotIn("private-host", " ".join(unavailable.evidence))

        with (
            patch("fermah_preflight.diagnostics.docker.platform.system", return_value="Linux"),
            patch(
                "fermah_preflight.diagnostics.docker.bounded_subprocess.run",
                side_effect=[
                    command_result("docker", "Docker version 27.4.1"),
                    subprocess.TimeoutExpired("docker", timeout=8),
                ],
            ),
        ):
            timed_out = check_docker_daemon()
        self.assertIn("Docker daemon query timed out", timed_out.evidence[0])

    def test_malformed_server_version_is_unavailable(self) -> None:
        with (
            patch("fermah_preflight.diagnostics.docker.platform.system", return_value="Linux"),
            patch(
                "fermah_preflight.diagnostics.docker.bounded_subprocess.run",
                side_effect=[
                    command_result("docker", "Docker version 27.4.1"),
                    command_result("docker", "server version unknown"),
                ],
            ),
        ):
            result = check_docker_daemon()

        self.assertEqual(result.status, DiagnosticStatus.WARNING)
        self.assertIn("Docker client version: 27.4.1", result.evidence)
        self.assertIn("Docker server version: unavailable.", result.evidence)


class DockerContextTests(unittest.TestCase):
    def test_reports_context_names_without_endpoint_details(self) -> None:
        with (
            patch("fermah_preflight.diagnostics.docker.platform.system", return_value="Windows"),
            patch(
                "fermah_preflight.diagnostics.docker.bounded_subprocess.run",
                side_effect=[
                    command_result("docker", "desktop-linux\n"),
                    command_result("docker", "default\ndesktop-linux\n"),
                ],
            ) as run,
        ):
            result = check_docker_context()

        self.assertEqual(result.status, DiagnosticStatus.PASS)
        self.assertIn("Active Docker context: desktop-linux", result.evidence)
        self.assertIn("Available Docker contexts: default, desktop-linux", result.evidence)
        self.assertIn("Docker endpoint information: not reported.", result.evidence)
        self.assertNotIn("tcp://", " ".join(result.evidence))
        self.assertEqual(
            run.call_args_list[1].args[0],
            ["docker", "context", "ls", "--format", "{{.Name}}"],
        )

    def test_context_failures_and_unsafe_names_are_not_exposed(self) -> None:
        with (
            patch("fermah_preflight.diagnostics.docker.platform.system", return_value="Linux"),
            patch(
                "fermah_preflight.diagnostics.docker.bounded_subprocess.run",
                side_effect=[
                    command_result("docker", "tcp://user:password@host:2376"),
                    command_result("docker", "default\ntcp://user:password@host:2376\n"),
                ],
            ),
        ):
            result = check_docker_context()

        self.assertEqual(result.status, DiagnosticStatus.WARNING)
        output = " ".join(result.evidence)
        self.assertNotIn("password", output)
        self.assertNotIn("tcp://", output)
        self.assertIn("unsafe to display", output)

    def test_missing_cli_and_context_list_failure_are_reported(self) -> None:
        with (
            patch("fermah_preflight.diagnostics.docker.platform.system", return_value="Linux"),
            patch(
                "fermah_preflight.diagnostics.docker.bounded_subprocess.run",
                side_effect=FileNotFoundError(),
            ),
        ):
            missing = check_docker_context()
        self.assertIn("Docker CLI: missing", missing.evidence[0])

        with (
            patch("fermah_preflight.diagnostics.docker.platform.system", return_value="Linux"),
            patch(
                "fermah_preflight.diagnostics.docker.bounded_subprocess.run",
                side_effect=[
                    command_result("docker", "default"),
                    subprocess.TimeoutExpired("docker", timeout=8),
                ],
            ),
        ):
            timed_out = check_docker_context()
        self.assertIn("Available Docker contexts: unavailable (command timed out).", timed_out.evidence)


class DockerSecurityAndRuntimeTests(unittest.TestCase):
    def test_identifies_rootless_only_when_explicit_and_lists_runtimes(self) -> None:
        with (
            patch("fermah_preflight.diagnostics.docker.platform.system", return_value="Linux"),
            patch(
                "fermah_preflight.diagnostics.docker.bounded_subprocess.run",
                side_effect=[
                    command_result("docker", '["name=seccomp,profile=builtin","name=rootless"]'),
                    command_result("docker", '{"runc":{"path":"/private/runc"},"nvidia":{"path":"/private/nvidia"}}'),
                ],
            ),
        ):
            result = check_docker_security_and_runtimes()

        self.assertEqual(result.status, DiagnosticStatus.PASS)
        self.assertIn(
            "Rootless Docker: yes (explicitly indicated by server security options).",
            result.evidence,
        )
        self.assertIn("Configured Docker runtimes: nvidia, runc", result.evidence)
        self.assertIn("NVIDIA runtime listed: yes.", result.evidence)
        output = " ".join(result.evidence)
        self.assertNotIn("/private", output)
        self.assertIn("does not prove that GPU containers work", result.explanation)

    def test_rootless_is_unknown_when_not_explicitly_indicated(self) -> None:
        with (
            patch("fermah_preflight.diagnostics.docker.platform.system", return_value="Linux"),
            patch(
                "fermah_preflight.diagnostics.docker.bounded_subprocess.run",
                side_effect=[
                    command_result("docker", '["name=seccomp,profile=builtin"]'),
                    command_result("docker", '{"runc":{"path":"runc"}}'),
                ],
            ),
        ):
            result = check_docker_security_and_runtimes()

        self.assertIn("Rootless Docker: not identified; status unknown.", result.evidence)
        self.assertIn("NVIDIA runtime listed: no.", result.evidence)
        self.assertNotIn("rootless Docker: no", " ".join(result.evidence).casefold())

    def test_unsafe_runtime_names_make_inventory_incomplete_without_disclosure(self) -> None:
        cases = (
            ('{"runc":{"path":"runc"},"unsafe/runtime":{}}', "runc"),
            ('{"unsafe/runtime":{}}', "none reported"),
        )
        for runtime_json, expected_inventory in cases:
            with self.subTest(runtime_json=runtime_json):
                with (
                    patch(
                        "fermah_preflight.diagnostics.docker.platform.system",
                        return_value="Linux",
                    ),
                    patch(
                        "fermah_preflight.diagnostics.docker.bounded_subprocess.run",
                        side_effect=[
                            command_result("docker", '["name=seccomp,profile=builtin"]'),
                            command_result("docker", runtime_json),
                        ],
                    ),
                ):
                    result = check_docker_security_and_runtimes()

            output = " ".join(result.evidence)
            self.assertEqual(result.status, DiagnosticStatus.WARNING)
            self.assertIn(expected_inventory, output)
            self.assertIn("unsafe runtime names were filtered", output)
            self.assertIn("inventory is incomplete", output)
            self.assertIn("NVIDIA runtime listed: unknown", output)
            self.assertNotIn("unsafe/runtime", output)

    def test_malformed_or_unavailable_server_information_is_reported(self) -> None:
        with (
            patch("fermah_preflight.diagnostics.docker.platform.system", return_value="Linux"),
            patch(
                "fermah_preflight.diagnostics.docker.bounded_subprocess.run",
                side_effect=[
                    command_result("docker", "not-json"),
                    command_result("docker", returncode=1, stderr="permission denied"),
                ],
            ),
        ):
            result = check_docker_security_and_runtimes()

        self.assertEqual(result.status, DiagnosticStatus.WARNING)
        self.assertIn("Rootless Docker: unknown (security options output was malformed).", result.evidence)
        self.assertIn("Configured Docker runtimes: unavailable (Docker daemon access denied (permission denied)).", result.evidence)


class OptionalContainerToolTests(unittest.TestCase):
    def test_nvidia_ctk_version_is_reported(self) -> None:
        with (
            patch("fermah_preflight.diagnostics.docker.platform.system", return_value="Windows"),
            patch(
                "fermah_preflight.diagnostics.docker.bounded_subprocess.run",
                return_value=command_result(
                    "nvidia-ctk",
                    "NVIDIA Container Toolkit CLI version 1.17.8\n",
                ),
            ),
        ):
            result = check_nvidia_container_toolkit()

        self.assertEqual(result.status, DiagnosticStatus.PASS)
        self.assertIn("nvidia-ctk version: 1.17.8", result.evidence)

    def test_missing_or_malformed_nvidia_ctk_is_unavailable(self) -> None:
        with (
            patch("fermah_preflight.diagnostics.docker.platform.system", return_value="Linux"),
            patch(
                "fermah_preflight.diagnostics.docker.bounded_subprocess.run",
                side_effect=FileNotFoundError(),
            ),
        ):
            missing = check_nvidia_container_toolkit()
        self.assertEqual(missing.status, DiagnosticStatus.WARNING)
        self.assertIn("nvidia-ctk: unavailable (command not found).", missing.evidence)

        with (
            patch("fermah_preflight.diagnostics.docker.platform.system", return_value="Linux"),
            patch(
                "fermah_preflight.diagnostics.docker.bounded_subprocess.run",
                return_value=command_result("nvidia-ctk", "unrelated build 2024.01.01"),
            ),
        ):
            malformed = check_nvidia_container_toolkit()
        self.assertEqual(malformed.status, DiagnosticStatus.WARNING)
        self.assertIn("malformed", malformed.evidence[0])

    def test_docker_compose_version_and_non_requirement_absence(self) -> None:
        with (
            patch("fermah_preflight.diagnostics.docker.platform.system", return_value="Windows"),
            patch(
                "fermah_preflight.diagnostics.docker.bounded_subprocess.run",
                return_value=command_result("docker", "v2.35.1\n"),
            ),
        ):
            found = check_docker_compose()
        self.assertEqual(found.status, DiagnosticStatus.PASS)
        self.assertIn("Docker Compose version: 2.35.1", found.evidence)

        with (
            patch("fermah_preflight.diagnostics.docker.platform.system", return_value="Windows"),
            patch(
                "fermah_preflight.diagnostics.docker.bounded_subprocess.run",
                return_value=command_result(
                    "docker",
                    returncode=1,
                    stderr="'compose' is not a docker command",
                ),
            ),
        ):
            missing = check_docker_compose()
        self.assertEqual(missing.status, DiagnosticStatus.WARNING)
        self.assertIn("Docker Compose plugin is unavailable", missing.evidence[0])
        self.assertIn("not treated as a Fermah failure", missing.explanation)


if __name__ == "__main__":
    unittest.main()
