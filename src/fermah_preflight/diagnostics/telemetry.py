"""Read-only inventory checks for OpenTelemetry Collector tooling."""

import platform
import re
import shutil
import subprocess
from dataclasses import dataclass

from . import bounded_subprocess
from .model import DiagnosticResult, DiagnosticStatus

_COMMAND_TIMEOUT_SECONDS = 8
_VERSION_PATTERN = re.compile(
    r"\bversion\s*:?\s*v?(\d+\.\d+\.\d+(?:[-+][A-Za-z0-9.-]+)?)",
    re.IGNORECASE,
)
_STANDALONE_VERSION_PATTERN = re.compile(
    r"^\s*v?(\d+\.\d+\.\d+(?:[-+][A-Za-z0-9.-]+)?)\s*$",
    re.IGNORECASE,
)
_SAFE_UNIT_NAME_PATTERN = re.compile(r"[A-Za-z0-9_.-]+")
_COLLECTOR_IMAGE_NAMES = frozenset(
    {
        "opentelemetry-collector",
        "opentelemetry-collector-contrib",
    }
)
_SAFE_SERVICE_STATES = frozenset(
    {"active", "inactive", "failed", "activating", "deactivating", "maintenance", "reloading"}
)
_SYSTEMD_UNAVAILABLE_MARKERS = (
    "system has not been booted with systemd",
    "failed to connect to bus",
    "not running systemd",
)


@dataclass(frozen=True)
class _CommandOutcome:
    """Command output and failure classification without exposing raw errors."""

    stdout: str | None
    stderr: str = ""
    returncode: int | None = None
    issue: str | None = None

    @property
    def succeeded(self) -> bool:
        return self.issue is None and self.returncode == 0


def _run_command(executable: str, arguments: tuple[str, ...]) -> _CommandOutcome:
    """Run a bounded read-only command without a shell."""
    try:
        completed = bounded_subprocess.run(
            [executable, *arguments],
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

    return _CommandOutcome(
        stdout=completed.stdout,
        stderr=completed.stderr or "",
        returncode=completed.returncode,
        issue=None if completed.returncode == 0 else "command failed",
    )


def _version_from_output(output: str | None) -> str | None:
    if not output:
        return None
    match = _VERSION_PATTERN.search(output)
    if match is None:
        match = _STANDALONE_VERSION_PATTERN.fullmatch(output)
    return match.group(1) if match is not None else None


def _telemetry_result(
    check_id: str,
    title: str,
    status: DiagnosticStatus,
    explanation: str,
    evidence: tuple[str, ...],
) -> DiagnosticResult:
    return DiagnosticResult(
        check_id=check_id,
        category="telemetry",
        title=title,
        status=status,
        explanation=explanation,
        evidence=evidence,
    )


def _collector_binary_evidence(binary: str) -> tuple[str, bool]:
    executable = shutil.which(binary)
    if executable is None:
        return f"{binary}: unavailable (executable not found).", False

    outcome = _run_command(executable, ("--version",))
    if outcome.issue == "command not found":
        return (
            f"{binary}: executable disappeared before its version could be queried.",
            False,
        )
    if outcome.issue == "command timed out":
        return f"{binary}: executable detected; version query timed out.", False
    if outcome.issue == "command output exceeded the safety limit":
        return f"{binary}: executable detected; version output exceeded the safety limit.", False
    if outcome.issue == "permission denied":
        return f"{binary}: executable detected; execution permission denied.", False
    if outcome.issue is not None:
        if outcome.returncode is not None:
            return (
                f"{binary}: executable detected; version query failed "
                f"(exit code {outcome.returncode}).",
                False,
            )
        return f"{binary}: executable detected; version query failed.", False

    version = _version_from_output(outcome.stdout)
    if version is None:
        return f"{binary}: executable detected; version output was malformed.", False
    return f"{binary} version: {version}.", True


def check_otel_collector_binaries() -> DiagnosticResult:
    """Report availability and version of the core and contrib Collector CLIs."""
    binaries = ("otelcol", "otelcol-contrib")
    outcomes = tuple(_collector_binary_evidence(binary) for binary in binaries)
    evidence = tuple(item[0] for item in outcomes)
    all_versions_found = all(item[1] for item in outcomes)
    return _telemetry_result(
        "telemetry.collector_tools",
        "OpenTelemetry Collector tools",
        DiagnosticStatus.PASS if all_versions_found else DiagnosticStatus.WARNING,
        (
            "Collector executable versions are local inventory only; they do "
            "not establish that telemetry is configured or working."
        ),
        evidence,
    )


def _systemd_manager_unavailable(outcome: _CommandOutcome) -> bool:
    error_text = outcome.stderr.casefold()
    return any(marker in error_text for marker in _SYSTEMD_UNAVAILABLE_MARKERS)


def _service_matches(unit_name: str) -> bool:
    normalized = unit_name.casefold()
    return "otel" in normalized or "opentelemetry" in normalized


def _service_entries(output: str) -> tuple[list[tuple[str, str]], bool, bool]:
    services: list[tuple[str, str]] = []
    unsafe_match_found = False
    unknown_state_found = False
    for line in output.splitlines():
        fields = line.split()
        if len(fields) < 3 or fields[0].casefold() == "unit":
            continue
        unit_name, _, active_state = fields[:3]
        if not unit_name.casefold().endswith(".service") or not _service_matches(unit_name):
            continue
        if not _SAFE_UNIT_NAME_PATTERN.fullmatch(unit_name):
            unsafe_match_found = True
            continue
        normalized_state = active_state.casefold()
        if normalized_state not in _SAFE_SERVICE_STATES:
            normalized_state = "unknown"
            unknown_state_found = True
        services.append((unit_name, normalized_state))
    return services, unsafe_match_found, unknown_state_found


def check_systemd_otel_services() -> DiagnosticResult:
    """List matching systemd unit names and active states on Linux only."""
    check_id = "telemetry.systemd_services"
    title = "OpenTelemetry systemd services"
    if platform.system() != "Linux":
        return _telemetry_result(
            check_id,
            title,
            DiagnosticStatus.UNSUPPORTED,
            "systemd service discovery is implemented only for Linux.",
            ("systemd was not queried on this platform.",),
        )

    systemctl = shutil.which("systemctl")
    if systemctl is None:
        return _telemetry_result(
            check_id,
            title,
            DiagnosticStatus.UNSUPPORTED,
            "systemd service discovery is unsupported because systemctl is unavailable.",
            ("systemd manager and service states are unknown.",),
        )

    outcome = _run_command(
        systemctl,
        ("list-units", "--type=service", "--all", "--no-legend", "--no-pager", "--plain"),
    )
    if not outcome.succeeded:
        if outcome.issue == "command not found" or _systemd_manager_unavailable(outcome):
            return _telemetry_result(
                check_id,
                title,
                DiagnosticStatus.UNSUPPORTED,
                "The systemd manager is unavailable in this Linux environment.",
                ("No service state was inferred.",),
            )
        if outcome.issue == "command timed out":
            reason = "service query timed out"
        elif outcome.issue == "permission denied":
            reason = "permission denied"
        elif outcome.returncode is not None:
            reason = f"service query failed (exit code {outcome.returncode})"
        else:
            reason = "service query failed"
        return _telemetry_result(
            check_id,
            title,
            DiagnosticStatus.WARNING,
            "systemd service discovery did not complete; availability and service states are uncertain.",
            (f"systemctl: {reason}.",),
        )

    services, unsafe_match_found, unknown_state_found = _service_entries(
        outcome.stdout or ""
    )
    evidence: list[str] = ["systemd manager: available."]
    if services:
        evidence.extend(
            f"Service: {unit_name}; active state: {active_state}."
            for unit_name, active_state in services
        )
    else:
        evidence.append(
            "No OpenTelemetry-related service names were positively identified; "
            "this does not establish that telemetry is absent."
        )
    if unsafe_match_found:
        evidence.append("A matching service name was not displayed because it contained unsafe characters.")
    if unknown_state_found:
        evidence.append("An unrecognized service state was redacted as unknown.")

    return _telemetry_result(
        check_id,
        title,
        DiagnosticStatus.PASS
        if services and not unsafe_match_found and not unknown_state_found
        else DiagnosticStatus.WARNING,
        "Service inventory is informational and does not establish that telemetry is configured or working.",
        tuple(evidence),
    )


def _is_collector_image(image: str) -> bool:
    without_digest = image.split("@", 1)[0]
    last_component = without_digest.rsplit("/", 1)[-1]
    image_name = last_component.rsplit(":", 1)[0]
    return image_name.casefold() in _COLLECTOR_IMAGE_NAMES


def check_docker_otel_collectors() -> DiagnosticResult:
    """Count running containers positively identified by Collector image name."""
    check_id = "telemetry.docker_collectors"
    title = "Docker OpenTelemetry Collector containers"
    docker = shutil.which("docker")
    if docker is None:
        return _telemetry_result(
            check_id,
            title,
            DiagnosticStatus.WARNING,
            "Docker-based Collector inventory is unavailable; container and daemon state are unknown.",
            ("Docker CLI: unavailable (executable not found).",),
        )

    outcome = _run_command(
        docker,
        ("ps", "--no-trunc", "--format", "{{.Image}}"),
    )
    if not outcome.succeeded:
        if outcome.issue == "command not found":
            reason = "Docker CLI disappeared before the query ran"
        elif outcome.issue == "command timed out":
            reason = "container query timed out"
        elif outcome.issue == "permission denied":
            reason = "permission denied"
        elif outcome.returncode is not None:
            reason = f"container query failed (exit code {outcome.returncode})"
        else:
            reason = "container query failed"
        return _telemetry_result(
            check_id,
            title,
            DiagnosticStatus.WARNING,
            "Docker-based Collector inventory did not complete; container state is unknown.",
            (f"Docker: {reason}.",),
        )

    collector_count = sum(
        1
        for image in (outcome.stdout or "").splitlines()
        if image.strip() and _is_collector_image(image.strip())
    )
    if collector_count:
        evidence = (
            f"Running OpenTelemetry Collector containers positively identified: {collector_count}.",
            "Container image names and metadata are not displayed.",
        )
        status = DiagnosticStatus.PASS
    else:
        evidence = (
            "No running containers were positively identified by known Collector image names.",
            "Custom images may not be identifiable; Collector absence and telemetry function are not inferred.",
        )
        status = DiagnosticStatus.WARNING
    return _telemetry_result(
        check_id,
        title,
        status,
        "Container inventory is informational and does not establish that telemetry is configured or working.",
        evidence,
    )
