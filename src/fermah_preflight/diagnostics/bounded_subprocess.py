"""Run diagnostic commands with bounded captured output."""

import subprocess
import threading
import time
from collections.abc import Sequence

MAX_COMMAND_OUTPUT_BYTES = 1024 * 1024
_READ_CHUNK_BYTES = 8192


class CommandOutputLimitExceeded(subprocess.SubprocessError):
    """Raised when a command emits more than the permitted captured output."""


def run(
    command: Sequence[str],
    *,
    timeout: float,
    shell: bool = False,
    max_output_bytes: int = MAX_COMMAND_OUTPUT_BYTES,
) -> subprocess.CompletedProcess[str]:
    """Capture combined stdout/stderr without retaining more than the byte limit."""
    if shell:
        raise ValueError("shell execution is not permitted")
    if max_output_bytes < 1:
        raise ValueError("max_output_bytes must be positive")

    args = list(command)
    deadline = time.monotonic() + timeout
    process = subprocess.Popen(
        args,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        shell=False,
        bufsize=0,
    )
    output_lock = threading.Lock()
    output_bytes = [0]
    stdout_data = bytearray()
    stderr_data = bytearray()
    output_limit_reached = threading.Event()
    reader_failed = threading.Event()
    reader_errors: list[Exception] = []

    def drain(stream, target: bytearray) -> None:
        try:
            while True:
                chunk = stream.read(_READ_CHUNK_BYTES)
                if not chunk:
                    return
                with output_lock:
                    remaining = max_output_bytes - output_bytes[0]
                    retained = min(len(chunk), remaining)
                    target.extend(chunk[:retained])
                    output_bytes[0] += retained
                    if retained < len(chunk):
                        output_limit_reached.set()
        except (OSError, ValueError) as error:
            with output_lock:
                reader_errors.append(error)
            reader_failed.set()

    assert process.stdout is not None
    assert process.stderr is not None
    readers = (
        threading.Thread(
            target=drain,
            args=(process.stdout, stdout_data),
            daemon=True,
        ),
        threading.Thread(
            target=drain,
            args=(process.stderr, stderr_data),
            daemon=True,
        ),
    )

    def terminate() -> None:
        if process.poll() is None:
            try:
                process.kill()
            except OSError:
                if process.poll() is None:
                    raise
        process.wait()

    try:
        for reader in readers:
            reader.start()

        timed_out = False
        while process.poll() is None:
            if output_limit_reached.is_set() or reader_failed.is_set():
                break
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                timed_out = True
                break
            time.sleep(min(remaining, 0.01))

        if timed_out or output_limit_reached.is_set() or reader_failed.is_set():
            terminate()
        else:
            try:
                process.wait(timeout=max(0.0, deadline - time.monotonic()))
            except subprocess.TimeoutExpired:
                timed_out = True
                terminate()

        for reader in readers:
            reader.join(timeout=max(0.0, deadline - time.monotonic()))
        if any(reader.is_alive() for reader in readers):
            timed_out = True
            terminate()

        if timed_out:
            raise subprocess.TimeoutExpired(args, timeout)
        if output_limit_reached.is_set():
            raise CommandOutputLimitExceeded()
        if reader_errors:
            raise OSError("could not capture command output") from reader_errors[0]

        return subprocess.CompletedProcess(
            args=args,
            returncode=process.returncode,
            stdout=stdout_data.decode("utf-8", errors="replace"),
            stderr=stderr_data.decode("utf-8", errors="replace"),
        )
    except BaseException:
        terminate()
        raise
    finally:
        process.stdout.close()
        process.stderr.close()
