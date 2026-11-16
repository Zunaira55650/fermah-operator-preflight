"""Plain-text rendering for diagnostic scan results."""

import json
from collections import Counter
from collections.abc import Mapping, Sequence
from datetime import datetime, timezone
from typing import Literal, TypedDict

from .diagnostics.model import DiagnosticResult, DiagnosticStatus

REPORT_SCHEMA_VERSION = "1.0"
ReportCommand = Literal["scan", "config-check", "security-check", "audit"]
READINESS_EXPLANATION = (
    "No complete, verified operator requirements are evaluated by these checks."
)


class ReadinessReport(TypedDict):
    status: str
    explanation: str


class ReportSummary(TypedDict):
    total_checks: int
    status_counts: dict[str, int]
    readiness: ReadinessReport


class CheckReport(TypedDict):
    check_id: str
    category: str
    title: str
    status: str
    explanation: str
    evidence: list[str]
    remediation: str | None


class SectionSummary(TypedDict):
    total_checks: int
    status_counts: dict[str, int]


class ReportSection(TypedDict):
    title: str
    summary: SectionSummary
    checks: list[CheckReport]


class DiagnosticReport(TypedDict):
    schema_version: str
    command: ReportCommand
    generated_at: str
    summary: ReportSummary
    checks: list[CheckReport]


class AuditDiagnosticReport(DiagnosticReport):
    sections: dict[str, ReportSection]


AuditSections = Mapping[str, tuple[str, Sequence[DiagnosticResult]]]


def _status_counts(results: Sequence[DiagnosticResult]) -> dict[str, int]:
    counts = Counter(result.status.value for result in results)
    return {
        status.value: counts[status.value]
        for status in DiagnosticStatus
    }


def _check_reports(results: Sequence[DiagnosticResult]) -> list[CheckReport]:
    return [
        {
            "check_id": result.check_id,
            "category": result.category,
            "title": result.title,
            "status": result.status.value,
            "explanation": result.explanation,
            "evidence": list(result.evidence),
            "remediation": result.remediation,
        }
        for result in results
    ]


def format_report(
    results: Sequence[DiagnosticResult],
    *,
    title: str = "diagnostic scan",
    sections: AuditSections | None = None,
) -> str:
    """Format diagnostic results as a readable, dependency-free terminal report."""
    heading = f"Fermah Operator Preflight - {title}"
    lines = [
        heading,
        "=" * len(heading),
        "",
    ]

    result_groups = (
        ((section_title, section_results) for section_title, section_results in sections.values())
        if sections is not None
        else ((None, results),)
    )
    for section_title, section_results in result_groups:
        if section_title is not None:
            lines.extend([section_title, "-" * len(section_title)])
        for result in section_results:
            lines.extend(
                [
                    f"[{result.status.value}] {result.title} ({result.check_id})",
                    f"  Category: {result.category}",
                    f"  Explanation: {result.explanation}",
                ]
            )
            lines.extend(f"  Evidence: {item}" for item in result.evidence)
            if result.remediation is not None:
                lines.append(f"  Remediation: {result.remediation}")
            lines.append("")
        if section_title is not None:
            section_counts = Counter(result.status for result in section_results)
            lines.append(
                "Section summary: "
                + ", ".join(
                    f"{status.value} {section_counts[status]}"
                    for status in DiagnosticStatus
                )
            )
            lines.append("")

    counts = Counter(result.status for result in results)
    summary = ", ".join(
        f"{status.value} {counts[status]}"
        for status in DiagnosticStatus
    )
    lines.extend(
        [
            f"Summary: {summary}",
            (
                "Readiness: Not assessed. These environment checks do not "
                "establish complete operator readiness."
            ),
        ]
    )
    return "\n".join(lines)


def build_report(
    command: ReportCommand,
    results: Sequence[DiagnosticResult],
    *,
    generated_at: datetime | None = None,
    sections: AuditSections | None = None,
) -> DiagnosticReport | AuditDiagnosticReport:
    """Build the stable, JSON-compatible diagnostic report structure."""
    timestamp = datetime.now(timezone.utc) if generated_at is None else generated_at
    if timestamp.tzinfo is None or timestamp.utcoffset() is None:
        raise ValueError("generated_at must be timezone-aware")

    counts = _status_counts(results)
    report: DiagnosticReport = {
        "schema_version": REPORT_SCHEMA_VERSION,
        "command": command,
        "generated_at": (
            timestamp.astimezone(timezone.utc)
            .isoformat(timespec="seconds")
            .replace("+00:00", "Z")
        ),
        "summary": {
            "total_checks": len(results),
            "status_counts": counts,
            "readiness": {
                "status": "NOT_ASSESSED",
                "explanation": READINESS_EXPLANATION,
            },
        },
        "checks": _check_reports(results),
    }
    if sections is None:
        return report

    return AuditDiagnosticReport(
        **report,
        sections={
            section_id: {
                "title": section_title,
                "summary": {
                    "total_checks": len(section_results),
                    "status_counts": _status_counts(section_results),
                },
                "checks": _check_reports(section_results),
            }
            for section_id, (section_title, section_results) in sections.items()
        },
    )


def format_json_report(
    command: ReportCommand,
    results: Sequence[DiagnosticResult],
    *,
    generated_at: datetime | None = None,
    sections: AuditSections | None = None,
) -> str:
    """Serialize a diagnostic report as strict, consistently formatted JSON."""
    return json.dumps(
        build_report(
            command,
            results,
            generated_at=generated_at,
            sections=sections,
        ),
        ensure_ascii=True,
        indent=2,
        allow_nan=False,
    )
