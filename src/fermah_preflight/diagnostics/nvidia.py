"""NVIDIA GPU and CUDA inventory using optional vendor command-line tools."""

import csv
import platform
import re
import subprocess
from dataclasses import dataclass
from io import StringIO

from . import bounded_subprocess
from .model import DiagnosticResult, DiagnosticStatus

_COMMAND_TIMEOUT_SECONDS = 8
_GPU_QUERY_ARGUMENTS = (
    "--query-gpu=index,name,memory.total,driver_version",
    "--format=csv,noheader",
)
_CUDA_VERSION_PATTERN = re.compile(r"CUDA Version:\s*(\d+(?:\.\d+)+)", re.IGNORECASE)
_TOOLKIT_VERSION_PATTERN = re.compile(
    r"\brelease\s+(\d+(?:\.\d+)+)", re.IGNORECASE
)
_VRAM_PATTERN = re.compile(
    r"(\d+(?:\.\d+)?)\s*(MiB|GiB|MB|GB)?", re.IGNORECASE
)


@dataclass(frozen=True)
class _CommandOutcome:
    """Outcome of an optional command without raising expected execution errors."""

    stdout: str | None
    issue: str | None = None

    @property
    def succeeded(self) -> bool:
        return self.issue is None


@dataclass(frozen=True)
class _NvidiaGpu:
    """One GPU record parsed from nvidia-smi query output."""

    index: int
    model: str
    vram: str | None
    driver_version: str | None


def _run_command(command: str, arguments: tuple[str, ...] = ()) -> _CommandOutcome:
    """Run an optional executable without a shell and with a finite timeout."""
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
    except (OSError, subprocess.SubprocessError) as error:
        return _CommandOutcome(
            stdout=None,
            issue=f"could not run command ({type(error).__name__})",
        )

    if completed.returncode != 0:
        return _CommandOutcome(
            stdout=None,
            issue=f"command failed with exit code {completed.returncode}",
        )
    return _CommandOutcome(stdout=completed.stdout)


def _supported_platform() -> bool:
    return platform.system().casefold() in {"windows", "linux"}


def _format_vram(value: str) -> str | None:
    match = _VRAM_PATTERN.fullmatch(value.strip())
    if match is None:
        return None
    amount, unit = match.groups()
    if float(amount) <= 0:
        return None
    return f"{amount} {unit or 'MiB'}"


def _parse_gpu_query(output: str) -> tuple[tuple[_NvidiaGpu, ...], int]:
    """Parse CSV GPU rows and count rows that cannot be interpreted."""
    gpus: list[_NvidiaGpu] = []
    malformed_rows = 0
    try:
        rows = csv.reader(StringIO(output), skipinitialspace=True)
        for row in rows:
            if not row or not any(value.strip() for value in row):
                continue
            if len(row) != 4:
                malformed_rows += 1
                continue
            try:
                index = int(row[0].strip())
            except ValueError:
                malformed_rows += 1
                continue

            model = row[1].strip()
            if index < 0 or not model:
                malformed_rows += 1
                continue
            driver_version = row[3].strip()
            if driver_version.casefold() in {"", "n/a", "na"}:
                driver_version = ""
            gpus.append(
                _NvidiaGpu(
                    index=index,
                    model=model,
                    vram=_format_vram(row[2]),
                    driver_version=driver_version or None,
                )
            )
    except csv.Error:
        malformed_rows += 1
    return tuple(gpus), malformed_rows


def check_nvidia_gpu_inventory() -> DiagnosticResult:
    """Detect NVIDIA GPUs and report model, index, VRAM, and driver per device."""
    check_id = "hardware.nvidia_gpu_inventory"
    if not _supported_platform():
        return DiagnosticResult(
            check_id=check_id,
            category="hardware",
            title="NVIDIA GPU inventory",
            status=DiagnosticStatus.UNSUPPORTED,
            explanation="NVIDIA inventory is supported only on Windows and Linux.",
            evidence=("GPU and driver presence was not checked on this platform.",),
        )

    outcome = _run_command("nvidia-smi", _GPU_QUERY_ARGUMENTS)
    if not outcome.succeeded:
        return DiagnosticResult(
            check_id=check_id,
            category="hardware",
            title="NVIDIA GPU inventory",
            status=DiagnosticStatus.WARNING,
            explanation=(
                "NVIDIA inventory tooling is unavailable or failed. This does not "
                "confirm that NVIDIA hardware or a driver is absent."
            ),
            evidence=(
                f"nvidia-smi: {outcome.issue}.",
                "GPU and driver presence: unknown.",
                "NVIDIA driver information: unavailable from nvidia-smi.",
            ),
        )

    gpus, malformed_rows = _parse_gpu_query(outcome.stdout or "")
    evidence: list[str] = []
    if gpus:
        evidence.append(f"NVIDIA GPUs detected: {len(gpus)}")
        for gpu in gpus:
            evidence.append(f"GPU {gpu.index}: {gpu.model}")
            evidence.append(
                f"GPU {gpu.index} total VRAM: {gpu.vram or 'unavailable in nvidia-smi output'}"
            )
            evidence.append(
                f"GPU {gpu.index} driver version: "
                f"{gpu.driver_version or 'unavailable in nvidia-smi output'}"
            )
        driver_versions = sorted(
            {gpu.driver_version for gpu in gpus if gpu.driver_version}
        )
        evidence.append(
            "NVIDIA driver information: available ("
            + ", ".join(driver_versions)
            + ")"
            if driver_versions
            else "NVIDIA driver information: unavailable in GPU query output."
        )
    elif malformed_rows:
        evidence.extend(
            [
                "NVIDIA GPUs detected: unavailable because query output was malformed.",
                f"Malformed nvidia-smi GPU rows: {malformed_rows}",
                "GPU and driver presence: unknown.",
                "NVIDIA driver information: unavailable because query output was malformed.",
            ]
        )
    else:
        evidence.extend(
            [
                "nvidia-smi completed successfully but reported no NVIDIA GPU rows.",
                "Physical NVIDIA hardware absence is not confirmed by this result.",
                "NVIDIA driver information: unavailable because no GPU row was reported.",
            ]
        )

    complete = bool(gpus) and malformed_rows == 0 and all(
        gpu.vram is not None and gpu.driver_version is not None for gpu in gpus
    )
    if malformed_rows:
        evidence.append(f"Malformed nvidia-smi GPU rows: {malformed_rows}")
    return DiagnosticResult(
        check_id=check_id,
        category="hardware",
        title="NVIDIA GPU inventory",
        status=DiagnosticStatus.PASS if complete else DiagnosticStatus.WARNING,
        explanation=(
            "Detected GPU and driver details are host inventory only; they do "
            "not establish Fermah compatibility or readiness."
        ),
        evidence=tuple(evidence),
    )


def _reported_cuda_version() -> tuple[str | None, str | None]:
    """Return CUDA version exposed by the NVIDIA driver and any collection issue."""
    outcome = _run_command("nvidia-smi")
    if not outcome.succeeded:
        return None, f"nvidia-smi {outcome.issue}"
    match = _CUDA_VERSION_PATTERN.search(outcome.stdout or "")
    if match is None:
        return None, "nvidia-smi output did not include a CUDA Version field"
    return match.group(1), None


def _installed_toolkit_version() -> tuple[str | None, str | None]:
    """Return the installed CUDA Toolkit version reported by nvcc."""
    outcome = _run_command("nvcc", ("--version",))
    if not outcome.succeeded:
        return None, f"nvcc {outcome.issue}"
    match = _TOOLKIT_VERSION_PATTERN.search(outcome.stdout or "")
    if match is None:
        return None, "nvcc output did not include a toolkit release version"
    return match.group(1), None


def check_cuda_versions() -> DiagnosticResult:
    """Report driver-supported CUDA separately from the installed Toolkit."""
    check_id = "hardware.cuda_versions"
    if not _supported_platform():
        return DiagnosticResult(
            check_id=check_id,
            category="hardware",
            title="CUDA version information",
            status=DiagnosticStatus.UNSUPPORTED,
            explanation="CUDA version inventory is supported only on Windows and Linux.",
            evidence=("CUDA driver and Toolkit versions were not checked on this platform.",),
        )

    driver_version, driver_issue = _reported_cuda_version()
    toolkit_version, toolkit_issue = _installed_toolkit_version()
    evidence = [
        (
            f"CUDA version reported by NVIDIA driver: {driver_version}"
            if driver_version
            else f"CUDA version reported by NVIDIA driver: unavailable ({driver_issue})."
        ),
        (
            f"Installed CUDA Toolkit version (nvcc): {toolkit_version}"
            if toolkit_version
            else f"Installed CUDA Toolkit version (nvcc): unavailable ({toolkit_issue})."
        ),
    ]
    complete = driver_version is not None and toolkit_version is not None
    return DiagnosticResult(
        check_id=check_id,
        category="hardware",
        title="CUDA version information",
        status=DiagnosticStatus.PASS if complete else DiagnosticStatus.WARNING,
        explanation=(
            "The driver's reported CUDA support and the separately installed "
            "CUDA Toolkit are distinct versions; neither value is a Fermah compatibility check."
        ),
        evidence=tuple(evidence),
    )
