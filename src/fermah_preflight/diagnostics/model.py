"""Typed, immutable results emitted by diagnostic checks."""

from dataclasses import dataclass
from enum import Enum


class DiagnosticStatus(Enum):
    """Outcome of a diagnostic check."""

    PASS = "PASS"
    WARNING = "WARNING"
    FAIL = "FAIL"
    UNSUPPORTED = "UNSUPPORTED"


@dataclass(frozen=True)
class DiagnosticResult:
    """Structured outcome and supporting evidence for one diagnostic check."""

    check_id: str
    category: str
    title: str
    status: DiagnosticStatus
    explanation: str
    evidence: tuple[str, ...] = ()
    remediation: str | None = None

    def __post_init__(self) -> None:
        """Reject incomplete results so consumers can render them reliably."""
        for field_name in ("check_id", "category", "title", "explanation"):
            value = getattr(self, field_name)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{field_name} must be a non-empty string")

        if not isinstance(self.status, DiagnosticStatus):
            raise TypeError("status must be a DiagnosticStatus")
        if not isinstance(self.evidence, tuple) or any(
            not isinstance(item, str) or not item.strip() for item in self.evidence
        ):
            raise ValueError("evidence must be a tuple of non-empty strings")
        if self.remediation is not None and (
            not isinstance(self.remediation, str) or not self.remediation.strip()
        ):
            raise ValueError("remediation must be a non-empty string when provided")
