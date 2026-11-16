"""Local CPU, memory, and storage measurements from standard-library APIs."""

import ctypes
import ntpath
import os
import platform
import shutil
from pathlib import Path

from .model import DiagnosticResult, DiagnosticStatus

_GIB = 1024**3
_KIB = 1024


class _MemoryStatusEx(ctypes.Structure):
    """Windows MEMORYSTATUSEX structure for the native memory API."""

    _fields_ = [
        ("dwLength", ctypes.c_ulong),
        ("dwMemoryLoad", ctypes.c_ulong),
        ("ullTotalPhys", ctypes.c_ulonglong),
        ("ullAvailPhys", ctypes.c_ulonglong),
        ("ullTotalPageFile", ctypes.c_ulonglong),
        ("ullAvailPageFile", ctypes.c_ulonglong),
        ("ullTotalVirtual", ctypes.c_ulonglong),
        ("ullAvailVirtual", ctypes.c_ulonglong),
        ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
    ]


def _read_linux_memory_info(
    meminfo_path: Path = Path("/proc/meminfo"),
) -> tuple[int | None, int | None]:
    """Read total and available physical memory in bytes from procfs."""
    values: dict[str, int] = {}
    with meminfo_path.open("r", encoding="ascii") as meminfo:
        for line in meminfo:
            key, separator, raw_value = line.partition(":")
            if not separator or key not in {"MemTotal", "MemAvailable"}:
                continue
            parts = raw_value.split()
            if len(parts) != 2 or parts[1] != "kB":
                continue
            try:
                amount_kib = int(parts[0])
            except ValueError:
                continue
            if amount_kib >= 0:
                values[key] = amount_kib * _KIB

    return values.get("MemTotal"), values.get("MemAvailable")


def _read_windows_memory_info() -> tuple[int, int]:
    """Read total and available physical memory through GlobalMemoryStatusEx."""
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    global_memory_status_ex = kernel32.GlobalMemoryStatusEx
    global_memory_status_ex.argtypes = [ctypes.POINTER(_MemoryStatusEx)]
    global_memory_status_ex.restype = ctypes.c_int

    status = _MemoryStatusEx()
    status.dwLength = ctypes.sizeof(_MemoryStatusEx)
    if not global_memory_status_ex(ctypes.byref(status)):
        error_code = ctypes.get_last_error()
        raise OSError(error_code, "GlobalMemoryStatusEx failed")
    return status.ullTotalPhys, status.ullAvailPhys


def _format_gib(value: int) -> str:
    """Format a byte count as GiB to two decimal places."""
    return f"{value / _GIB:.2f} GiB"


def _measurement_status(complete: bool) -> DiagnosticStatus:
    return DiagnosticStatus.PASS if complete else DiagnosticStatus.WARNING


def check_cpu_inventory() -> DiagnosticResult:
    """Report processor architecture, logical core count, and available model."""
    architecture = platform.machine().strip()
    logical_cores = os.cpu_count()
    processor = platform.processor().strip()
    evidence = [
        f"Processor architecture: {architecture}"
        if architecture
        else "Processor architecture: unavailable."
    ]
    evidence.append(
        f"Logical CPU cores: {logical_cores}"
        if logical_cores is not None and logical_cores > 0
        else "Logical CPU core count: unavailable."
    )
    evidence.append(
        f"Processor information: {processor}"
        if processor
        else "Processor information: unavailable from the host API."
    )

    complete = bool(architecture) and logical_cores is not None and logical_cores > 0
    return DiagnosticResult(
        check_id="hardware.cpu_inventory",
        category="hardware",
        title="CPU inventory",
        status=_measurement_status(complete),
        explanation=(
            "This is observed host inventory only. The reported CPU count is "
            "logical cores, not physical cores; no Fermah hardware requirement is applied."
        ),
        evidence=tuple(evidence),
    )


def check_memory_inventory() -> DiagnosticResult:
    """Report total and available physical memory on Windows or Linux."""
    system_name = platform.system()
    measurement_error: OSError | UnicodeError | None = None
    if system_name == "Windows":
        try:
            total_bytes, available_bytes = _read_windows_memory_info()
        except (OSError, UnicodeError) as error:
            total_bytes, available_bytes = None, None
            measurement_error = error
    elif system_name == "Linux":
        try:
            total_bytes, available_bytes = _read_linux_memory_info()
        except (OSError, UnicodeError) as error:
            total_bytes, available_bytes = None, None
            measurement_error = error
    else:
        return DiagnosticResult(
            check_id="hardware.memory_inventory",
            category="hardware",
            title="Memory inventory",
            status=DiagnosticStatus.UNSUPPORTED,
            explanation=f"Memory inventory is not implemented for {system_name or 'this operating system'}.",
            evidence=("Supported measurement sources: Windows native API and Linux /proc/meminfo.",),
        )

    total_display = (
        _format_gib(total_bytes)
        if total_bytes is not None and total_bytes > 0
        else None
    )
    available_display = (
        _format_gib(available_bytes)
        if available_bytes is not None
        and available_bytes >= 0
        and total_bytes is not None
        and total_bytes > 0
        and available_bytes <= total_bytes
        else None
    )
    valid_total = total_display is not None
    valid_available = available_display is not None
    evidence: list[str] = [
        f"Total RAM: {total_display}"
        if total_display is not None
        else "Total RAM: unavailable."
    ]
    evidence.append(
        f"Available RAM: {available_display}"
        if available_display is not None
        else "Available RAM: unavailable."
    )
    if measurement_error is not None:
        evidence.append(
            f"Memory measurement error: {type(measurement_error).__name__}."
        )

    complete = valid_total and valid_available
    return DiagnosticResult(
        check_id="hardware.memory_inventory",
        category="hardware",
        title="Memory inventory",
        status=_measurement_status(complete),
        explanation=(
            "Memory values are observed host measurements, not an assessment "
            "against Fermah requirements."
        ),
        evidence=tuple(evidence),
    )


def _windows_system_drive() -> str | None:
    """Resolve the Windows system drive without falling back to the working drive."""
    drive = os.environ.get("SystemDrive", "").strip()
    if not drive:
        system_root = os.environ.get("SystemRoot", "").strip()
        drive = ntpath.splitdrive(system_root)[0]
    if not drive:
        return None
    return ntpath.join(drive, "\\")


def _linux_root_space() -> tuple[int, int, int]:
    """Return root filesystem total, used, and unprivileged-available bytes."""
    usage = shutil.disk_usage("/")
    return usage.total, usage.used, usage.free


def check_storage_inventory() -> DiagnosticResult:
    """Report total, used, and available space on the system filesystem."""
    system_name = platform.system()
    root = "system filesystem"
    try:
        if system_name == "Windows":
            root = _windows_system_drive()
            if root is None:
                return DiagnosticResult(
                    check_id="hardware.storage_inventory",
                    category="hardware",
                    title="Storage inventory",
                    status=DiagnosticStatus.WARNING,
                    explanation="The Windows system drive could not be identified.",
                    evidence=(
                        "System filesystem: unavailable (SystemDrive and SystemRoot are unset).",
                        "Total, used, and available space: unavailable.",
                    ),
                )
            usage = shutil.disk_usage(root)
            total_bytes, used_bytes, available_bytes = (
                usage.total,
                usage.used,
                usage.free,
            )
        elif system_name == "Linux":
            root = "/"
            total_bytes, used_bytes, available_bytes = _linux_root_space()
        else:
            return DiagnosticResult(
                check_id="hardware.storage_inventory",
                category="hardware",
                title="Storage inventory",
                status=DiagnosticStatus.UNSUPPORTED,
                explanation=f"Storage inventory is not implemented for {system_name or 'this operating system'}.",
                evidence=("Supported system filesystems: Windows system drive and Linux root (/).",),
            )
    except OSError as error:
        return DiagnosticResult(
            check_id="hardware.storage_inventory",
            category="hardware",
            title="Storage inventory",
            status=DiagnosticStatus.WARNING,
            explanation="System filesystem space could not be measured.",
            evidence=(
                f"Filesystem: {root}",
                f"Storage measurement error: {type(error).__name__}.",
                "Total, used, and available space: unavailable.",
            ),
        )

    valid_values = (
        total_bytes > 0
        and used_bytes >= 0
        and available_bytes >= 0
        and used_bytes <= total_bytes
        and available_bytes <= total_bytes
    )
    evidence = [f"System filesystem: {root}"]
    if valid_values:
        evidence.extend(
            [
                f"Total space: {_format_gib(total_bytes)}",
                f"Used space: {_format_gib(used_bytes)}",
                f"Available space: {_format_gib(available_bytes)}",
            ]
        )
    else:
        evidence.append("Total, used, and available space: unavailable (invalid host values).")

    return DiagnosticResult(
        check_id="hardware.storage_inventory",
        category="hardware",
        title="Storage inventory",
        status=_measurement_status(valid_values),
        explanation=(
            "System filesystem space is observed inventory only; no Fermah "
            "storage requirement is applied."
        ),
        evidence=tuple(evidence),
    )
