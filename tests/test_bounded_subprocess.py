import subprocess
import sys
import unittest

from fermah_preflight.diagnostics.bounded_subprocess import (
    CommandOutputLimitExceeded,
    run,
)


class BoundedSubprocessTests(unittest.TestCase):
    def test_output_at_limit_is_preserved(self) -> None:
        completed = run(
            [sys.executable, "-c", "print('x' * 16, end='')"],
            timeout=3,
            max_output_bytes=16,
        )

        self.assertEqual(completed.returncode, 0)
        self.assertEqual(completed.stdout, "x" * 16)

    def test_combined_stdout_and_stderr_over_limit_is_rejected(self) -> None:
        command = [
            sys.executable,
            "-c",
            "import sys; sys.stdout.write('x' * 32); sys.stderr.write('y' * 32)",
        ]

        with self.assertRaises(CommandOutputLimitExceeded):
            run(command, timeout=3, max_output_bytes=32)

    def test_timeout_remains_enforced(self) -> None:
        with self.assertRaises(subprocess.TimeoutExpired):
            run(
                [sys.executable, "-c", "import time; time.sleep(5)"],
                timeout=0.1,
            )

    def test_shell_execution_is_rejected(self) -> None:
        with self.assertRaises(ValueError):
            run([sys.executable, "-c", "pass"], timeout=3, shell=True)


if __name__ == "__main__":
    unittest.main()
