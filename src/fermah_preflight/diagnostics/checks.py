"""Host fact checks that do not assume undocumented Fermah requirements."""

import platform
import shlex
import sys
from pathlib import Path

from .model import DiagnosticResult, DiagnosticStatus


def _read_os_release() -> dict[str, str]:
    """Read relevant identity fields from Linux's os-release file."""
    contents = Path("/etc/os-release").read_text(encoding="utf-8")
    values: dict[str, str] = {}
    relevant_keys = {"ID", "NAME", "PRETTY_NAME", "VERSION_ID"}
    for line in contents.splitlines():
        key, separator, raw_value = line.partition("=")
        if not separator or key not in relevant_keys:
            continue
        try:
            parts = shlex.split(raw_value, comments=False, posix=True)
        except ValueError:
            continue
        values[key] = parts[0] if parts else ""
    return values


def check_operating_system(system_name: str | None = None) -> DiagnosticResult:
    """Report host OS identity without asserting distribution compatibility."""
    detected_name = platform.system() if system_name is None else system_name
    release = platform.release()
    architecture = platform.machine()
    evidence: list[str] = []
    evidence.append(
        f"Detected operating system: {detected_name}"
        if detected_name
        else "Operating system name: unavailable."
    )
    evidence.append(
        f"Detected OS release: {release}"
        if release
        else "OS release: unavailable."
    )
    evidence.append(
        f"Detected architecture: {architecture}"
        if architecture
        else "Architecture: unavailable."
    )

    distribution: str | None = None
    os_release_error: OSError | UnicodeError | None = None
    if detected_name.strip().casefold() == "linux":
        try:
            os_release = _read_os_release()
        except (OSError, UnicodeError) as error:
            os_release = {}
            os_release_error = error
        distribution = os_release.get("PRETTY_NAME")
        if not distribution:
            name = os_release.get("NAME") or os_release.get("ID")
            version = os_release.get("VERSION_ID")
            if name:
                distribution = f"{name} {version}".strip() if version else name

        if distribution:
            evidence.append(f"Linux distribution: {distribution}")
        elif os_release_error is not None:
            evidence.append(
                "Linux distribution and version: unavailable "
                f"(/etc/os-release could not be read: {type(os_release_error).__name__})."
            )
        else:
            evidence.append(
                "Linux distribution and version: unavailable in /etc/os-release."
            )

    if detected_name.strip().casefold() == "linux":
        return DiagnosticResult(
            check_id="platform.operating_system",
            category="platform",
            title="Operating system",
            status=(
                DiagnosticStatus.PASS
                if release and architecture and distribution
                else DiagnosticStatus.WARNING
            ),
            explanation=(
                "Host OS identity was detected. Distribution details come from "
                "/etc/os-release; this does not assert Ubuntu or Fermah operator compatibility."
            ),
            evidence=tuple(evidence),
        )

    if detected_name.strip().casefold() == "windows":
        return DiagnosticResult(
            check_id="platform.operating_system",
            category="platform",
            title="Operating system",
            status=DiagnosticStatus.UNSUPPORTED,
            explanation=(
                "Windows is a development environment and cannot perform the "
                "complete target Ubuntu Prover diagnostics."
            ),
            evidence=tuple(evidence),
            remediation=(
                "Run the scan on an Ubuntu/Linux host to assess the target "
                "environment; this Windows scan does not establish operator readiness."
            ),
        )

    if not detected_name:
        return DiagnosticResult(
            check_id="platform.operating_system",
            category="platform",
            title="Operating system",
            status=DiagnosticStatus.UNSUPPORTED,
            explanation=(
                "The operating system could not be identified, so target "
                "Ubuntu/Linux diagnostics are unavailable."
            ),
            evidence=tuple(evidence),
            remediation="Run the scan on an Ubuntu/Linux host to assess the target environment.",
        )

    return DiagnosticResult(
        check_id="platform.operating_system",
        category="platform",
        title="Operating system",
        status=DiagnosticStatus.UNSUPPORTED,
        explanation=(
            f"{detected_name} is not identified as the "
            "target Ubuntu/Linux environment; target-specific diagnostics are unavailable."
        ),
        evidence=tuple(evidence),
        remediation="Run the scan on an Ubuntu/Linux host to assess the target environment.",
    )


def check_system_architecture(architecture: str | None = None) -> DiagnosticResult:
    """Report the host architecture without asserting an unsupported requirement."""
    detected_architecture = (
        platform.machine() if architecture is None else architecture
    )
    if not detected_architecture.strip():
        return DiagnosticResult(
            check_id="platform.architecture",
            category="platform",
            title="System architecture",
            status=DiagnosticStatus.UNSUPPORTED,
            explanation="The system architecture could not be detected.",
            evidence=("No architecture value was reported by the host.",),
        )

    return DiagnosticResult(
        check_id="platform.architecture",
        category="platform",
        title="System architecture",
        status=DiagnosticStatus.PASS,
        explanation=(
            "The host architecture was detected. No Fermah-specific architecture "
            "compatibility requirement has been established."
        ),
        evidence=(f"Detected architecture: {detected_architecture}",),
    )


def check_python_runtime_version(
    version: tuple[int, int, int] | None = None,
) -> DiagnosticResult:
    """Report the running Python version without inventing a support range."""
    detected_version = (
        (sys.version_info.major, sys.version_info.minor, sys.version_info.micro)
        if version is None
        else version
    )
    if (
        not isinstance(detected_version, tuple)
        or len(detected_version) != 3
        or any(
            not isinstance(part, int) or part < 0
            for part in detected_version
        )
    ):
        return DiagnosticResult(
            check_id="runtime.python_version",
            category="runtime",
            title="Python runtime version",
            status=DiagnosticStatus.UNSUPPORTED,
            explanation="A valid Python runtime version could not be detected.",
            evidence=("The runtime did not provide a valid major.minor.micro version.",),
        )

    version_text = ".".join(str(part) for part in detected_version)
    return DiagnosticResult(
        check_id="runtime.python_version",
        category="runtime",
        title="Python runtime version",
        status=DiagnosticStatus.PASS,
        explanation=(
            "The active Python runtime was detected. No Fermah-specific supported "
            "Python version range has been established, so this is not a compatibility check."
        ),
        evidence=(f"Detected Python version: {version_text}",),
    )
