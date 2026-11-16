import subprocess
import unittest
from unittest.mock import patch

from fermah_preflight.diagnostics import (
    DiagnosticStatus,
    check_cuda_versions,
    check_nvidia_gpu_inventory,
)
from fermah_preflight.diagnostics.bounded_subprocess import (
    CommandOutputLimitExceeded,
)


def command_result(command: str, output: str, returncode: int = 0) -> subprocess.CompletedProcess[str]:
    return subprocess.CompletedProcess(
        args=[command],
        returncode=returncode,
        stdout=output,
        stderr="",
    )


class NvidiaGpuInventoryTests(unittest.TestCase):
    def test_reports_a_single_gpu_and_driver(self) -> None:
        output = "0, NVIDIA GeForce RTX 4090, 24564 MiB, 555.42.02\n"
        with (
            patch("fermah_preflight.diagnostics.nvidia.platform.system", return_value="Windows"),
            patch(
                "fermah_preflight.diagnostics.nvidia.bounded_subprocess.run",
                return_value=command_result("nvidia-smi", output),
            ) as run,
        ):
            result = check_nvidia_gpu_inventory()

        self.assertEqual(result.status, DiagnosticStatus.PASS)
        self.assertIn("NVIDIA GPUs detected: 1", result.evidence)
        self.assertIn("GPU 0: NVIDIA GeForce RTX 4090", result.evidence)
        self.assertIn("GPU 0 total VRAM: 24564 MiB", result.evidence)
        self.assertIn("GPU 0 driver version: 555.42.02", result.evidence)
        self.assertIn("NVIDIA driver information: available (555.42.02)", result.evidence)
        self.assertEqual(run.call_args.args[0][:2], ["nvidia-smi", "--query-gpu=index,name,memory.total,driver_version"])
        self.assertIs(run.call_args.kwargs["shell"], False)
        self.assertEqual(run.call_args.kwargs["timeout"], 8)

    def test_detects_multiple_gpus_and_csv_quoted_models(self) -> None:
        output = (
            '0, "NVIDIA A100, PCIe", 81920 MiB, 550.54.15\n'
            "1, NVIDIA A10, 23028 MiB, 550.54.15\n"
        )
        with (
            patch("fermah_preflight.diagnostics.nvidia.platform.system", return_value="Linux"),
            patch(
                "fermah_preflight.diagnostics.nvidia.bounded_subprocess.run",
                return_value=command_result("nvidia-smi", output),
            ),
        ):
            result = check_nvidia_gpu_inventory()

        self.assertEqual(result.status, DiagnosticStatus.PASS)
        self.assertIn("NVIDIA GPUs detected: 2", result.evidence)
        self.assertIn("GPU 0: NVIDIA A100, PCIe", result.evidence)
        self.assertIn("GPU 1: NVIDIA A10", result.evidence)

    def test_missing_tool_does_not_claim_hardware_or_driver_absence(self) -> None:
        with (
            patch("fermah_preflight.diagnostics.nvidia.platform.system", return_value="Windows"),
            patch(
                "fermah_preflight.diagnostics.nvidia.bounded_subprocess.run",
                side_effect=FileNotFoundError(),
            ),
        ):
            result = check_nvidia_gpu_inventory()

        self.assertEqual(result.status, DiagnosticStatus.WARNING)
        self.assertIn("nvidia-smi: command not found.", result.evidence)
        self.assertIn("GPU and driver presence: unknown.", result.evidence)
        self.assertIn(
            "NVIDIA driver information: unavailable from nvidia-smi.",
            result.evidence,
        )
        self.assertIn("does not confirm", result.explanation)

    def test_nonzero_exit_and_timeout_are_reported_without_raising(self) -> None:
        with (
            patch("fermah_preflight.diagnostics.nvidia.platform.system", return_value="Linux"),
            patch(
                "fermah_preflight.diagnostics.nvidia.bounded_subprocess.run",
                return_value=command_result("nvidia-smi", "", returncode=9),
            ),
        ):
            failed = check_nvidia_gpu_inventory()
        self.assertEqual(failed.status, DiagnosticStatus.WARNING)
        self.assertIn("command failed with exit code 9", failed.evidence[0])

        with (
            patch("fermah_preflight.diagnostics.nvidia.platform.system", return_value="Linux"),
            patch(
                "fermah_preflight.diagnostics.nvidia.bounded_subprocess.run",
                side_effect=subprocess.TimeoutExpired("nvidia-smi", timeout=8),
            ),
        ):
            timed_out = check_nvidia_gpu_inventory()
        self.assertEqual(timed_out.status, DiagnosticStatus.WARNING)
        self.assertIn("command timed out", timed_out.evidence[0])

    def test_malformed_and_empty_output_are_not_treated_as_detected_gpus(self) -> None:
        with (
            patch("fermah_preflight.diagnostics.nvidia.platform.system", return_value="Linux"),
            patch(
                "fermah_preflight.diagnostics.nvidia.bounded_subprocess.run",
                return_value=command_result("nvidia-smi", "not,a,gpu,row,format\n"),
            ),
        ):
            malformed = check_nvidia_gpu_inventory()
        self.assertEqual(malformed.status, DiagnosticStatus.WARNING)
        self.assertTrue(
            any("query output was malformed" in item for item in malformed.evidence)
        )

        with (
            patch("fermah_preflight.diagnostics.nvidia.platform.system", return_value="Linux"),
            patch(
                "fermah_preflight.diagnostics.nvidia.bounded_subprocess.run",
                return_value=command_result("nvidia-smi", ""),
            ),
        ):
            empty = check_nvidia_gpu_inventory()
        self.assertEqual(empty.status, DiagnosticStatus.WARNING)
        self.assertIn(
            "Physical NVIDIA hardware absence is not confirmed by this result.",
            empty.evidence,
        )

    def test_unavailable_platform_is_explicitly_unsupported(self) -> None:
        with patch("fermah_preflight.diagnostics.nvidia.platform.system", return_value="Darwin"):
            result = check_nvidia_gpu_inventory()

        self.assertEqual(result.status, DiagnosticStatus.UNSUPPORTED)
        self.assertIn("not checked on this platform", result.evidence[0])

    def test_oversized_nvidia_output_is_reported_as_unavailable(self) -> None:
        with (
            patch("fermah_preflight.diagnostics.nvidia.platform.system", return_value="Linux"),
            patch(
                "fermah_preflight.diagnostics.nvidia.bounded_subprocess.run",
                side_effect=CommandOutputLimitExceeded(),
            ),
        ):
            result = check_nvidia_gpu_inventory()

        self.assertEqual(result.status, DiagnosticStatus.WARNING)
        self.assertIn(
            "nvidia-smi: command output exceeded the safety limit.",
            result.evidence,
        )


class CudaVersionTests(unittest.TestCase):
    def test_reports_driver_cuda_and_installed_toolkit_separately(self) -> None:
        driver_output = (
            "NVIDIA-SMI 555.42.02  Driver Version: 555.42.02  CUDA Version: 12.5\n"
        )
        toolkit_output = (
            "Cuda compilation tools, release 12.4, V12.4.131\n"
        )
        with (
            patch("fermah_preflight.diagnostics.nvidia.platform.system", return_value="Windows"),
            patch(
                "fermah_preflight.diagnostics.nvidia.bounded_subprocess.run",
                side_effect=[
                    command_result("nvidia-smi", driver_output),
                    command_result("nvcc", toolkit_output),
                ],
            ) as run,
        ):
            result = check_cuda_versions()

        self.assertEqual(result.status, DiagnosticStatus.PASS)
        self.assertIn("CUDA version reported by NVIDIA driver: 12.5", result.evidence)
        self.assertIn("Installed CUDA Toolkit version (nvcc): 12.4", result.evidence)
        self.assertIn("distinct versions", result.explanation)
        self.assertEqual(run.call_args_list[0].args[0], ["nvidia-smi"])
        self.assertEqual(run.call_args_list[1].args[0], ["nvcc", "--version"])
        self.assertTrue(all(call.kwargs["shell"] is False for call in run.call_args_list))

    def test_missing_nvidia_smi_and_nvcc_are_reported_independently(self) -> None:
        with (
            patch("fermah_preflight.diagnostics.nvidia.platform.system", return_value="Linux"),
            patch(
                "fermah_preflight.diagnostics.nvidia.bounded_subprocess.run",
                side_effect=FileNotFoundError(),
            ),
        ):
            result = check_cuda_versions()

        self.assertEqual(result.status, DiagnosticStatus.WARNING)
        self.assertIn(
            "CUDA version reported by NVIDIA driver: unavailable (nvidia-smi command not found).",
            result.evidence,
        )
        self.assertIn(
            "Installed CUDA Toolkit version (nvcc): unavailable (nvcc command not found).",
            result.evidence,
        )

    def test_failed_or_malformed_version_output_is_unavailable(self) -> None:
        with (
            patch("fermah_preflight.diagnostics.nvidia.platform.system", return_value="Linux"),
            patch(
                "fermah_preflight.diagnostics.nvidia.bounded_subprocess.run",
                side_effect=[
                    command_result("nvidia-smi", "", returncode=1),
                    command_result("nvcc", "CUDA tools are present but no version is shown"),
                ],
            ),
        ):
            result = check_cuda_versions()

        self.assertEqual(result.status, DiagnosticStatus.WARNING)
        self.assertIn("nvidia-smi command failed with exit code 1", result.evidence[0])
        self.assertIn("nvcc output did not include a toolkit release version", result.evidence[1])

    def test_cuda_command_timeout_is_reported_without_stopping_the_other_probe(self) -> None:
        with (
            patch("fermah_preflight.diagnostics.nvidia.platform.system", return_value="Linux"),
            patch(
                "fermah_preflight.diagnostics.nvidia.bounded_subprocess.run",
                side_effect=[
                    subprocess.TimeoutExpired("nvidia-smi", timeout=8),
                    command_result(
                        "nvcc",
                        "Cuda compilation tools, release 12.3, V12.3.52\n",
                    ),
                ],
            ),
        ):
            result = check_cuda_versions()

        self.assertEqual(result.status, DiagnosticStatus.WARNING)
        self.assertIn("nvidia-smi command timed out", result.evidence[0])
        self.assertIn("Installed CUDA Toolkit version (nvcc): 12.3", result.evidence[1])

    def test_cuda_checks_are_unsupported_off_windows_and_linux(self) -> None:
        with patch("fermah_preflight.diagnostics.nvidia.platform.system", return_value="Darwin"):
            result = check_cuda_versions()

        self.assertEqual(result.status, DiagnosticStatus.UNSUPPORTED)
        self.assertIn("not checked on this platform", result.evidence[0])


if __name__ == "__main__":
    unittest.main()
