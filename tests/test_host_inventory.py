import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from fermah_preflight.diagnostics import (
    DiagnosticStatus,
    check_cpu_inventory,
    check_memory_inventory,
    check_operating_system,
    check_storage_inventory,
)
from fermah_preflight.diagnostics.checks import _read_os_release
from fermah_preflight.diagnostics.host_inventory import _read_linux_memory_info

_GIB = 1024**3


class OperatingSystemIdentityTests(unittest.TestCase):
    def test_linux_reports_release_architecture_and_os_release_distribution(self) -> None:
        with (
            patch("fermah_preflight.diagnostics.checks.platform.release", return_value="6.8.0-test"),
            patch("fermah_preflight.diagnostics.checks.platform.machine", return_value="x86_64"),
            patch(
                "fermah_preflight.diagnostics.checks._read_os_release",
                return_value={"ID": "ubuntu", "VERSION_ID": "24.04", "PRETTY_NAME": "Ubuntu 24.04 LTS"},
            ),
        ):
            result = check_operating_system("Linux")

        self.assertEqual(result.status, DiagnosticStatus.PASS)
        self.assertIn("Detected OS release: 6.8.0-test", result.evidence)
        self.assertIn("Detected architecture: x86_64", result.evidence)
        self.assertIn("Linux distribution: Ubuntu 24.04 LTS", result.evidence)
        self.assertIn("does not assert Ubuntu", result.explanation)

    def test_os_release_parser_handles_quotes_and_ignores_malformed_lines(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "os-release"
            path.write_text(
                'ID=ubuntu\nVERSION_ID="24.04"\nPRETTY_NAME="Ubuntu 24.04 LTS"\n'
                'NAME="Broken\nIGNORED=value\n',
                encoding="utf-8",
            )
            with patch(
                "fermah_preflight.diagnostics.checks.Path",
                return_value=path,
            ):
                values = _read_os_release()

        self.assertEqual(values["ID"], "ubuntu")
        self.assertEqual(values["VERSION_ID"], "24.04")
        self.assertEqual(values["PRETTY_NAME"], "Ubuntu 24.04 LTS")
        self.assertNotIn("NAME", values)

    def test_unavailable_linux_os_release_is_explicit_and_warns(self) -> None:
        with (
            patch("fermah_preflight.diagnostics.checks.platform.release", return_value="6.8"),
            patch("fermah_preflight.diagnostics.checks.platform.machine", return_value="x86_64"),
            patch(
                "fermah_preflight.diagnostics.checks._read_os_release",
                side_effect=PermissionError("unreadable"),
            ),
        ):
            result = check_operating_system("Linux")

        self.assertEqual(result.status, DiagnosticStatus.WARNING)
        self.assertTrue(
            any("PermissionError" in evidence for evidence in result.evidence)
        )

    def test_windows_remains_unsupported_and_reports_host_identity(self) -> None:
        with (
            patch("fermah_preflight.diagnostics.checks.platform.release", return_value="11"),
            patch("fermah_preflight.diagnostics.checks.platform.machine", return_value="AMD64"),
        ):
            result = check_operating_system("Windows")

        self.assertEqual(result.status, DiagnosticStatus.UNSUPPORTED)
        self.assertIn("Detected OS release: 11", result.evidence)
        self.assertIn("Detected architecture: AMD64", result.evidence)
        self.assertIn("complete target Ubuntu Prover diagnostics", result.explanation)


class CpuInventoryTests(unittest.TestCase):
    def test_reports_architecture_logical_cores_and_processor(self) -> None:
        with (
            patch("fermah_preflight.diagnostics.host_inventory.platform.machine", return_value="AMD64"),
            patch("fermah_preflight.diagnostics.host_inventory.platform.processor", return_value="Example CPU"),
            patch("fermah_preflight.diagnostics.host_inventory.os.cpu_count", return_value=16),
        ):
            result = check_cpu_inventory()

        self.assertEqual(result.status, DiagnosticStatus.PASS)
        self.assertIn("Processor architecture: AMD64", result.evidence)
        self.assertIn("Logical CPU cores: 16", result.evidence)
        self.assertIn("Processor information: Example CPU", result.evidence)
        self.assertIn("logical cores, not physical cores", result.explanation)

    def test_reports_unavailable_cpu_details_without_inventing_values(self) -> None:
        with (
            patch("fermah_preflight.diagnostics.host_inventory.platform.machine", return_value=""),
            patch("fermah_preflight.diagnostics.host_inventory.platform.processor", return_value=""),
            patch("fermah_preflight.diagnostics.host_inventory.os.cpu_count", return_value=None),
        ):
            result = check_cpu_inventory()

        self.assertEqual(result.status, DiagnosticStatus.WARNING)
        self.assertIn("Processor architecture: unavailable.", result.evidence)
        self.assertIn("Logical CPU core count: unavailable.", result.evidence)
        self.assertIn("Processor information: unavailable from the host API.", result.evidence)


class MemoryInventoryTests(unittest.TestCase):
    def test_reads_linux_meminfo_and_formats_gib(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "meminfo"
            path.write_text(
                "MemTotal: 16384000 kB\nMemAvailable: 8192000 kB\n",
                encoding="ascii",
            )
            total, available = _read_linux_memory_info(path)

        self.assertEqual(total, 16384000 * 1024)
        self.assertEqual(available, 8192000 * 1024)

    def test_linux_inventory_reports_total_and_available_ram(self) -> None:
        with (
            patch("fermah_preflight.diagnostics.host_inventory.platform.system", return_value="Linux"),
            patch(
                "fermah_preflight.diagnostics.host_inventory._read_linux_memory_info",
                return_value=(16 * _GIB, 6 * _GIB),
            ),
        ):
            result = check_memory_inventory()

        self.assertEqual(result.status, DiagnosticStatus.PASS)
        self.assertIn("Total RAM: 16.00 GiB", result.evidence)
        self.assertIn("Available RAM: 6.00 GiB", result.evidence)
        self.assertIn("not an assessment", result.explanation)

    def test_windows_inventory_uses_native_measurement_values(self) -> None:
        with (
            patch("fermah_preflight.diagnostics.host_inventory.platform.system", return_value="Windows"),
            patch(
                "fermah_preflight.diagnostics.host_inventory._read_windows_memory_info",
                return_value=(8 * _GIB, 2560 * 1024**2),
            ),
        ):
            result = check_memory_inventory()

        self.assertEqual(result.status, DiagnosticStatus.PASS)
        self.assertIn("Total RAM: 8.00 GiB", result.evidence)
        self.assertIn("Available RAM: 2.50 GiB", result.evidence)

    def test_missing_meminfo_values_and_permission_errors_are_explicit(self) -> None:
        with (
            patch("fermah_preflight.diagnostics.host_inventory.platform.system", return_value="Linux"),
            patch(
                "fermah_preflight.diagnostics.host_inventory._read_linux_memory_info",
                return_value=(8 * _GIB, None),
            ),
        ):
            partial = check_memory_inventory()
        self.assertEqual(partial.status, DiagnosticStatus.WARNING)
        self.assertIn("Available RAM: unavailable.", partial.evidence)

        with (
            patch("fermah_preflight.diagnostics.host_inventory.platform.system", return_value="Linux"),
            patch(
                "fermah_preflight.diagnostics.host_inventory._read_linux_memory_info",
                side_effect=PermissionError("denied"),
            ),
        ):
            denied = check_memory_inventory()
        self.assertEqual(denied.status, DiagnosticStatus.WARNING)
        self.assertIn("Memory measurement error: PermissionError.", denied.evidence)

    def test_windows_measurement_errors_and_unsupported_platforms_are_reported(self) -> None:
        with (
            patch("fermah_preflight.diagnostics.host_inventory.platform.system", return_value="Windows"),
            patch(
                "fermah_preflight.diagnostics.host_inventory._read_windows_memory_info",
                side_effect=OSError("native call failed"),
            ),
        ):
            failed = check_memory_inventory()
        self.assertEqual(failed.status, DiagnosticStatus.WARNING)
        self.assertIn("Memory measurement error: OSError.", failed.evidence)

        with patch("fermah_preflight.diagnostics.host_inventory.platform.system", return_value="Darwin"):
            unsupported = check_memory_inventory()
        self.assertEqual(unsupported.status, DiagnosticStatus.UNSUPPORTED)
        self.assertIn("not implemented for Darwin", unsupported.explanation)


class StorageInventoryTests(unittest.TestCase):
    def test_windows_uses_system_drive_and_reports_all_space_values(self) -> None:
        with (
            patch("fermah_preflight.diagnostics.host_inventory.platform.system", return_value="Windows"),
            patch.dict(os.environ, {"SystemDrive": "D:"}, clear=True),
            patch(
                "fermah_preflight.diagnostics.host_inventory.shutil.disk_usage",
                return_value=SimpleNamespace(total=100 * _GIB, used=40 * _GIB, free=60 * _GIB),
            ) as disk_usage,
        ):
            result = check_storage_inventory()

        disk_usage.assert_called_once_with("D:\\")
        self.assertEqual(result.status, DiagnosticStatus.PASS)
        self.assertIn("Total space: 100.00 GiB", result.evidence)
        self.assertIn("Used space: 40.00 GiB", result.evidence)
        self.assertIn("Available space: 60.00 GiB", result.evidence)

    def test_windows_system_root_is_fallback_for_the_system_drive(self) -> None:
        with (
            patch("fermah_preflight.diagnostics.host_inventory.platform.system", return_value="Windows"),
            patch.dict(os.environ, {"SystemRoot": "E:\\Windows"}, clear=True),
            patch(
                "fermah_preflight.diagnostics.host_inventory.shutil.disk_usage",
                return_value=SimpleNamespace(total=10 * _GIB, used=3 * _GIB, free=7 * _GIB),
            ) as disk_usage,
        ):
            result = check_storage_inventory()
        disk_usage.assert_called_once_with("E:\\")
        self.assertEqual(result.status, DiagnosticStatus.PASS)

    def test_windows_without_system_drive_information_warns(self) -> None:
        with (
            patch("fermah_preflight.diagnostics.host_inventory.platform.system", return_value="Windows"),
            patch.dict(os.environ, {}, clear=True),
        ):
            result = check_storage_inventory()
        self.assertEqual(result.status, DiagnosticStatus.WARNING)
        self.assertIn("SystemDrive and SystemRoot are unset", result.evidence[0])

    def test_windows_storage_permission_error_is_reported(self) -> None:
        with (
            patch("fermah_preflight.diagnostics.host_inventory.platform.system", return_value="Windows"),
            patch.dict(os.environ, {"SystemDrive": "C:"}, clear=True),
            patch(
                "fermah_preflight.diagnostics.host_inventory.shutil.disk_usage",
                side_effect=PermissionError("denied"),
            ),
        ):
            result = check_storage_inventory()

        self.assertEqual(result.status, DiagnosticStatus.WARNING)
        self.assertIn("Filesystem: C:\\", result.evidence)
        self.assertIn("Storage measurement error: PermissionError.", result.evidence)

    def test_linux_uses_root_filesystem_statistics(self) -> None:
        usage = SimpleNamespace(
            total=100 * _GIB,
            used=80 * _GIB,
            free=15 * _GIB,
        )
        with (
            patch("fermah_preflight.diagnostics.host_inventory.platform.system", return_value="Linux"),
            patch(
                "fermah_preflight.diagnostics.host_inventory.shutil.disk_usage",
                return_value=usage,
            ) as disk_usage,
        ):
            result = check_storage_inventory()

        disk_usage.assert_called_once_with("/")
        self.assertEqual(result.status, DiagnosticStatus.PASS)
        self.assertIn("System filesystem: /", result.evidence)
        self.assertIn("Total space: 100.00 GiB", result.evidence)
        self.assertIn("Used space: 80.00 GiB", result.evidence)
        self.assertIn("Available space: 15.00 GiB", result.evidence)

    def test_storage_errors_invalid_values_and_unsupported_platforms_are_explicit(self) -> None:
        with (
            patch("fermah_preflight.diagnostics.host_inventory.platform.system", return_value="Linux"),
            patch(
                "fermah_preflight.diagnostics.host_inventory.shutil.disk_usage",
                side_effect=PermissionError("denied"),
            ),
        ):
            failed = check_storage_inventory()
        self.assertEqual(failed.status, DiagnosticStatus.WARNING)
        self.assertIn("Storage measurement error: PermissionError.", failed.evidence)

        invalid_usage = SimpleNamespace(
            total=10,
            used=11,
            free=0,
        )
        with (
            patch("fermah_preflight.diagnostics.host_inventory.platform.system", return_value="Linux"),
            patch(
                "fermah_preflight.diagnostics.host_inventory.shutil.disk_usage",
                return_value=invalid_usage,
            ),
        ):
            invalid = check_storage_inventory()
        self.assertEqual(invalid.status, DiagnosticStatus.WARNING)
        self.assertIn("invalid host values", invalid.evidence[-1])

        with patch("fermah_preflight.diagnostics.host_inventory.platform.system", return_value="Darwin"):
            unsupported = check_storage_inventory()
        self.assertEqual(unsupported.status, DiagnosticStatus.UNSUPPORTED)
        self.assertIn("not implemented for Darwin", unsupported.explanation)


if __name__ == "__main__":
    unittest.main()
