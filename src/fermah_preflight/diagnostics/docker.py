"""Read-only Docker and container-tooling diagnostics."""

import json
import platform
import re
import subprocess
from dataclasses import dataclass
from typing import Any

from . import bounded_subprocess
from .model import DiagnosticResult, DiagnosticStatus

_COMMAND_TIMEOUT_SECONDS = 8
_VERSION_PATTERN = re.compile(
    r"v?(\d+\.\d+(?:\.\d+)?(?:[-+][A-Za-z0-9.-]+)?)",
    re.IGNORECASE,
)
_LABELED_VERSION_PATTERN = re.compile(
    r"\bNVIDIA Container Toolkit CLI version\s+v?(\d+\.\d+(?:\.\d+)+)",
    re.IGNORECASE,
)
_DOCKER_VERSION_PATTERN = re.compile(
    r"Docker version\s+v?(\d+(?:\.\d+){1,3})", re.IGNORECASE
)
_CONTEXT_NAME_PATTERN = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}")
_SAFE_RUNTIME_NAME_PATTERN = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}")


@dataclass(frozen=True)
class _CommandOutcome:
    """Command output and safe-to-classify failure information."""

    stdout: str | None
    stderr: str = ""
    returncode: int | None = None
    issue: str | None = None

    @property
    def succeeded(self) -> bool:
        return self.issue is None and self.returncode == 0


def _run_command(command: str, arguments: tuple[str, ...] = ()) -> _CommandOutcome:
    """Run one read-only command without a shell and with a finite timeout."""
    try:
        completed = bounded_subprocess.run(
            [command, *arguments],
            shell=False,
            timeout=_COMMAND_TIMEOUT_SECONDS,
        )
    except FileNotFoundError:
        return _CommandOutcome(stdout=None, issue="command not found")
    except subprocess.TimeoutExpired:
        return _CommandOutcome(stdout=None, issue="command timed out")
    except bounded_subprocess.CommandOutputLimitExceeded:
        return _CommandOutcome(stdout=None, issue="command output exceeded the safety limit")
    except PermissionError:
        return _CommandOutcome(stdout=None, issue="permission denied")
    except (OSError, subprocess.SubprocessError) as error:
        return _CommandOutcome(
            stdout=None,
            issue=f"could not run command ({type(error).__name__})",
        )

    issue = None if completed.returncode == 0 else "command failed"
    return _CommandOutcome(
        stdout=completed.stdout,
        stderr=completed.stderr or "",
        returncode=completed.returncode,
        issue=issue,
    )


def _version_from_text(output: str | None) -> str | None:
    if not output:
        return None
    text = output.strip()
    match = _VERSION_PATTERN.fullmatch(text)
    if match is not None:
        return match.group(1)
    match = _LABELED_VERSION_PATTERN.search(text)
    return match.group(1) if match else None


def _docker_client_version() -> tuple[str | None, _CommandOutcome]:
    outcome = _run_command("docker", ("--version",))
    if not outcome.succeeded:
        return None, outcome
    match = _DOCKER_VERSION_PATTERN.search(outcome.stdout or "")
    return (match.group(1) if match else None), outcome


def _platform_is_supported() -> bool:
    return platform.system().casefold() in {"windows", "linux"}


def _daemon_failure(outcome: _CommandOutcome) -> str:
    if outcome.issue == "command not found":
        return "Docker CLI is missing"
    if outcome.issue == "command timed out":
        return "Docker daemon query timed out"
    if outcome.issue == "permission denied":
        return "permission denied while running the Docker CLI"

    error_text = outcome.stderr.casefold()
    if any(
        marker in error_text
        for marker in ("permission denied", "access is denied", "access denied")
    ):
        return "Docker daemon access denied (permission denied)"
    if any(
        marker in error_text
        for marker in (
            "cannot connect",
            "connection refused",
            "error during connect",
            "is the docker daemon running",
            "the system cannot find the file specified",
            "docker daemon is not running",
        )
    ):
        return "Docker daemon unavailable"
    if outcome.returncode is not None:
        return f"Docker daemon query failed (exit code {outcome.returncode})"
    return "Docker daemon query failed"


def _compose_failure(outcome: _CommandOutcome) -> str:
    if outcome.issue == "command not found":
        return "Docker CLI is missing"
    if outcome.issue == "command timed out":
        return "Docker Compose query timed out"
    if outcome.issue == "permission denied":
        return "Docker Compose command permission denied"
    error_text = outcome.stderr.casefold()
    if "is not a docker command" in error_text or "unknown command" in error_text:
        return "Docker Compose plugin is unavailable"
    if outcome.returncode is not None:
        return f"Docker Compose command failed (exit code {outcome.returncode})"
    return "Docker Compose command failed"


def _docker_result(
    check_id: str,
    title: str,
    status: DiagnosticStatus,
    explanation: str,
    evidence: tuple[str, ...],
) -> DiagnosticResult:
    return DiagnosticResult(
        check_id=check_id,
        category="container",
        title=title,
        status=status,
        explanation=explanation,
        evidence=evidence,
    )


def check_docker_cli() -> DiagnosticResult:
    """Detect Docker CLI availability and report its version."""
    check_id = "container.docker_cli"
    if not _platform_is_supported():
        return _docker_result(
            check_id,
            "Docker CLI",
            DiagnosticStatus.UNSUPPORTED,
            "Docker CLI inventory is supported only on Windows and Linux.",
            ("Docker CLI availability was not checked on this platform.",),
        )

    version, outcome = _docker_client_version()
    if version is not None:
        return _docker_result(
            check_id,
            "Docker CLI",
            DiagnosticStatus.PASS,
            "Docker CLI version was detected; this does not establish daemon availability or operator compatibility.",
            (f"Docker CLI version: {version}",),
        )
    if outcome.issue == "command not found":
        evidence = ("Docker CLI: unavailable (command not found).",)
    elif outcome.issue == "command timed out":
        evidence = ("Docker CLI version query timed out.",)
    elif outcome.issue == "permission denied":
        evidence = ("Docker CLI could not be executed (permission denied).",)
    elif outcome.issue is not None:
        evidence = (f"Docker CLI version query failed ({outcome.issue}).",)
    else:
        evidence = ("Docker CLI version output was malformed or unavailable.",)
    return _docker_result(
        check_id,
        "Docker CLI",
        DiagnosticStatus.WARNING,
        "Docker CLI version information is unavailable; this is not a Fermah requirement assessment.",
        evidence,
    )


def check_docker_daemon() -> DiagnosticResult:
    """Report separate Docker client/server versions and daemon reachability."""
    check_id = "container.docker_daemon"
    title = "Docker daemon"
    explanation = (
        "Daemon reachability and versions are local environment facts, not a "
        "Fermah compatibility assessment."
    )
    if not _platform_is_supported():
        return _docker_result(
            check_id,
            title,
            DiagnosticStatus.UNSUPPORTED,
            "Docker daemon diagnostics are supported only on Windows and Linux.",
            ("Docker daemon reachability was not checked on this platform.",),
        )

    client_version, client_outcome = _docker_client_version()
    if client_outcome.issue == "command not found":
        return _docker_result(
            check_id,
            title,
            DiagnosticStatus.WARNING,
            explanation,
            (
                "Docker CLI: missing; daemon reachability and versions are unknown.",
                "Docker client version: unavailable.",
                "Docker server version: unavailable.",
            ),
        )
    if client_outcome.issue is not None:
        reason = (
            "Docker CLI query timed out"
            if client_outcome.issue == "command timed out"
            else f"Docker CLI query unavailable ({client_outcome.issue})"
        )
        return _docker_result(
            check_id,
            title,
            DiagnosticStatus.WARNING,
            explanation,
            (
                f"Docker daemon: unknown ({reason}).",
                "Docker client version: unavailable.",
                "Docker server version: unavailable.",
            ),
        )

    server_outcome = _run_command(
        "docker",
        ("version", "--format", "{{.Server.Version}}"),
    )
    server_version = (
        _version_from_text(server_outcome.stdout)
        if server_outcome.succeeded
        else None
    )
    if server_version is not None:
        complete = client_version is not None
        return _docker_result(
            check_id,
            title,
            DiagnosticStatus.PASS if complete else DiagnosticStatus.WARNING,
            explanation,
            (
                "Docker daemon: reachable.",
                f"Docker client version: {client_version or 'unavailable (malformed CLI output)'}",
                f"Docker server version: {server_version}",
            ),
        )

    failure = _daemon_failure(server_outcome)
    return _docker_result(
        check_id,
        title,
        DiagnosticStatus.WARNING,
        explanation,
        (
            f"Docker daemon: unavailable ({failure}).",
            f"Docker client version: {client_version or 'unavailable (malformed CLI output)'}",
            "Docker server version: unavailable.",
        ),
    )


def _safe_context_name(value: str) -> str | None:
    name = value.strip()
    return name if _CONTEXT_NAME_PATTERN.fullmatch(name) else None


def check_docker_context() -> DiagnosticResult:
    """Report active and available Docker context names without endpoints."""
    check_id = "container.docker_context"
    title = "Docker context"
    explanation = (
        "Only context names are shown. Docker endpoints and context configuration "
        "details are intentionally not collected or reported."
    )
    if not _platform_is_supported():
        return _docker_result(
            check_id,
            title,
            DiagnosticStatus.UNSUPPORTED,
            "Docker context diagnostics are supported only on Windows and Linux.",
            ("Docker contexts were not checked on this platform.",),
        )

    active_outcome = _run_command("docker", ("context", "show"))
    if active_outcome.issue == "command not found":
        return _docker_result(
            check_id,
            title,
            DiagnosticStatus.WARNING,
            explanation,
            (
                "Docker CLI: missing; active and available contexts are unknown.",
                "No endpoint information was collected.",
            ),
        )

    active_context: str | None = None
    active_issue: str | None = None
    if active_outcome.succeeded:
        lines = (active_outcome.stdout or "").splitlines()
        if len(lines) == 1:
            active_context = _safe_context_name(lines[0])
        if active_context is None:
            active_issue = "active context output was unavailable or unsafe to display"
    else:
        active_issue = (
            "active context query timed out"
            if active_outcome.issue == "command timed out"
            else "active context query failed"
        )

    contexts_outcome = _run_command(
        "docker",
        ("context", "ls", "--format", "{{.Name}}"),
    )
    context_names: list[str] = []
    malformed_names = 0
    if contexts_outcome.succeeded:
        for line in (contexts_outcome.stdout or "").splitlines():
            if not line.strip():
                continue
            name = _safe_context_name(line)
            if name is None:
                malformed_names += 1
            else:
                context_names.append(name)

    evidence = [
        f"Active Docker context: {active_context}"
        if active_context
        else f"Active Docker context: unavailable ({active_issue or 'unsafe name omitted'})."
    ]
    if contexts_outcome.succeeded:
        evidence.append(
            "Available Docker contexts: "
            + (", ".join(dict.fromkeys(context_names)) if context_names else "none reported")
        )
        if malformed_names:
            evidence.append(
                f"Context names omitted because they were unsafe to display: {malformed_names}"
            )
    else:
        failure = (
            "command timed out"
            if contexts_outcome.issue == "command timed out"
            else contexts_outcome.issue or "command failed"
        )
        evidence.append(f"Available Docker contexts: unavailable ({failure}).")
    evidence.append("Docker endpoint information: not reported.")

    complete = active_context is not None and contexts_outcome.succeeded and not malformed_names
    return _docker_result(
        check_id,
        title,
        DiagnosticStatus.PASS if complete else DiagnosticStatus.WARNING,
        explanation,
        tuple(evidence),
    )


def _has_rootless_option(security_options: list[str]) -> bool:
    for option in security_options:
        for item in option.split(","):
            key, separator, value = item.strip().partition("=")
            if separator and key.strip().casefold() == "name":
                if value.strip().casefold() == "rootless":
                    return True
            elif not separator and item.strip().casefold() == "rootless":
                return True
    return False


def _safe_runtime_names(value: Any) -> tuple[tuple[str, ...], bool] | None:
    if not isinstance(value, dict) or any(
        not isinstance(name, str) for name in value
    ):
        return None
    names = tuple(
        sorted(
            name
            for name in value
            if _SAFE_RUNTIME_NAME_PATTERN.fullmatch(name)
        )
    )
    return names, len(names) != len(value)


def check_docker_security_and_runtimes() -> DiagnosticResult:
    """Inspect rootless security options and configured runtime names only."""
    check_id = "container.docker_security_runtimes"
    title = "Docker security options and runtimes"
    explanation = (
        "Rootless mode is identified only when Docker explicitly reports it. "
        "Runtime presence does not prove that GPU containers work."
    )
    if not _platform_is_supported():
        return _docker_result(
            check_id,
            title,
            DiagnosticStatus.UNSUPPORTED,
            "Docker daemon security and runtime diagnostics are supported only on Windows and Linux.",
            ("Docker security options and runtimes were not checked on this platform.",),
        )

    security_outcome = _run_command(
        "docker",
        ("info", "--format", "{{json .SecurityOptions}}"),
    )
    runtimes_outcome = _run_command(
        "docker",
        ("info", "--format", "{{json .Runtimes}}"),
    )
    evidence: list[str] = []
    security_valid = False
    if security_outcome.succeeded:
        try:
            security_options = json.loads(security_outcome.stdout or "")
        except json.JSONDecodeError:
            security_options = None
        if isinstance(security_options, list) and all(
            isinstance(option, str) for option in security_options
        ):
            security_valid = True
            evidence.append(
                "Rootless Docker: yes (explicitly indicated by server security options)."
                if _has_rootless_option(security_options)
                else "Rootless Docker: not identified; status unknown."
            )
        else:
            evidence.append("Rootless Docker: unknown (security options output was malformed).")
    else:
        evidence.append(
            "Rootless Docker: unknown ("
            f"{_daemon_failure(security_outcome)})."
        )

    runtimes: tuple[str, ...] | None = None
    runtimes_filtered = False
    if runtimes_outcome.succeeded:
        try:
            runtime_data = json.loads(runtimes_outcome.stdout or "")
        except json.JSONDecodeError:
            runtime_data = None
        runtime_info = _safe_runtime_names(runtime_data)
        if runtime_info is None:
            evidence.append("Configured Docker runtimes: unavailable (output was malformed).")
        else:
            runtimes, runtimes_filtered = runtime_info
            inventory = ", ".join(runtimes) if runtimes else "none reported"
            if runtimes_filtered:
                evidence.append(
                    "Configured Docker runtimes: "
                    f"{inventory}; unsafe runtime names were filtered and "
                    "the inventory is incomplete."
                )
            else:
                evidence.append(f"Configured Docker runtimes: {inventory}")
            nvidia_listed = any(
                runtime.casefold() in {"nvidia", "nvidia-container-runtime"}
                for runtime in runtimes
            )
            if runtimes_filtered and not nvidia_listed:
                evidence.append(
                    "NVIDIA runtime listed: unknown (some runtime names were filtered)."
                )
            else:
                evidence.append(
                    f"NVIDIA runtime listed: {'yes' if nvidia_listed else 'no'}."
                )
    else:
        evidence.append(
            "Configured Docker runtimes: unavailable "
            f"({_daemon_failure(runtimes_outcome)})."
        )
        evidence.append("NVIDIA runtime listed: unknown.")

    complete = security_valid and runtimes is not None and not runtimes_filtered
    return _docker_result(
        check_id,
        title,
        DiagnosticStatus.PASS if complete else DiagnosticStatus.WARNING,
        explanation,
        tuple(evidence),
    )


def check_nvidia_container_toolkit() -> DiagnosticResult:
    """Report whether nvidia-ctk is available and its CLI version."""
    check_id = "container.nvidia_container_toolkit"
    title = "NVIDIA Container Toolkit"
    if not _platform_is_supported():
        return _docker_result(
            check_id,
            title,
            DiagnosticStatus.UNSUPPORTED,
            "NVIDIA Container Toolkit CLI detection is supported only on Windows and Linux.",
            ("nvidia-ctk was not checked on this platform.",),
        )

    outcome = _run_command("nvidia-ctk", ("--version",))
    if not outcome.succeeded:
        return _docker_result(
            check_id,
            title,
            DiagnosticStatus.WARNING,
            "nvidia-ctk availability is inventory only and is not a Fermah requirement assessment.",
            (f"nvidia-ctk: unavailable ({outcome.issue}).",),
        )
    version = _version_from_text(outcome.stdout)
    if version is None:
        return _docker_result(
            check_id,
            title,
            DiagnosticStatus.WARNING,
            "nvidia-ctk availability is inventory only and is not a Fermah requirement assessment.",
            ("nvidia-ctk version output was malformed or unavailable.",),
        )
    return _docker_result(
        check_id,
        title,
        DiagnosticStatus.PASS,
        "NVIDIA Container Toolkit CLI version was detected; this does not establish GPU container functionality.",
        (f"nvidia-ctk version: {version}",),
    )


def check_docker_compose() -> DiagnosticResult:
    """Report Docker Compose availability without treating it as a requirement."""
    check_id = "container.docker_compose"
    title = "Docker Compose"
    explanation = (
        "Docker Compose availability is reported for inventory only; its absence "
        "is not treated as a Fermah failure."
    )
    if not _platform_is_supported():
        return _docker_result(
            check_id,
            title,
            DiagnosticStatus.UNSUPPORTED,
            "Docker Compose detection is supported only on Windows and Linux.",
            ("Docker Compose was not checked on this platform.",),
        )

    outcome = _run_command("docker", ("compose", "version", "--short"))
    if not outcome.succeeded:
        reason = _compose_failure(outcome)
        return _docker_result(
            check_id,
            title,
            DiagnosticStatus.WARNING,
            explanation,
            (f"Docker Compose: unavailable ({reason}).",),
        )
    version = _version_from_text(outcome.stdout)
    if version is None:
        return _docker_result(
            check_id,
            title,
            DiagnosticStatus.WARNING,
            explanation,
            ("Docker Compose version output was malformed or unavailable.",),
        )
    return _docker_result(
        check_id,
        title,
        DiagnosticStatus.PASS,
        explanation,
        (f"Docker Compose version: {version}",),
    )
