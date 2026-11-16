"""Registration and execution for independently testable diagnostic checks."""

from collections.abc import Callable

from .model import DiagnosticResult

DiagnosticCheck = Callable[[], DiagnosticResult]


class DiagnosticRunner:
    """Run registered checks in registration order and collect their results."""

    def __init__(self) -> None:
        self._checks: dict[str, DiagnosticCheck] = {}

    def register(self, check_id: str, check: DiagnosticCheck) -> None:
        """Register a check under a unique identifier."""
        if not isinstance(check_id, str) or not check_id.strip():
            raise ValueError("check_id must be a non-empty string")
        if check_id in self._checks:
            raise ValueError(f"diagnostic check {check_id!r} is already registered")
        self._checks[check_id] = check

    def run(self) -> tuple[DiagnosticResult, ...]:
        """Execute all checks and return their results in registration order.

        Exceptions from checks are allowed to propagate so a broken diagnostic
        cannot be silently represented as a successful or incomplete scan.
        """
        results: list[DiagnosticResult] = []
        for check_id, check in self._checks.items():
            result = check()
            if not isinstance(result, DiagnosticResult):
                raise TypeError(f"check {check_id!r} did not return a DiagnosticResult")
            if result.check_id != check_id:
                raise ValueError(
                    f"check registered as {check_id!r} returned result "
                    f"for {result.check_id!r}"
                )
            results.append(result)
        return tuple(results)
