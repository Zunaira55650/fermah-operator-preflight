"""Read-only local security checks for the selected Prover Node configuration."""

import os
import platform
import stat
from pathlib import Path

from .config_audit import audit_configuration, default_config_path
from .model import DiagnosticResult, DiagnosticStatus

_REFERENCE_SCOPE_NOTE = (
    "No keystore or machine-secret file path is identified by the current "
    "audited configuration fields; no referenced secret files were searched or opened."
)


def _result(
    check_id: str,
    title: str,
    status: DiagnosticStatus,
    explanation: str,
    evidence: tuple[str, ...],
    remediation: str | None = None,
) -> DiagnosticResult:
    return DiagnosticResult(
        check_id=check_id,
        category="security",
        title=title,
        status=status,
        explanation=explanation,
        evidence=evidence,
        remediation=remediation,
    )


def _sensitive_values_result(
    audit_results: tuple[DiagnosticResult, ...] | None,
    *,
    unavailable_reason: str | None = None,
    unavailable_explanation: str | None = None,
    unavailable_status: DiagnosticStatus = DiagnosticStatus.WARNING,
) -> DiagnosticResult:
    privacy_result = (
        next(
            (item for item in audit_results if item.check_id == "config.privacy"),
            None,
        )
        if audit_results is not None
        else None
    )
    if privacy_result is not None:
        return _result(
            "security.sensitive_configuration",
            "Sensitive configuration values",
            DiagnosticStatus.PASS,
            "Sensitive values are summarized without displaying names or contents; this is not a security certification.",
            privacy_result.evidence,
        )

    return _result(
        "security.sensitive_configuration",
        "Sensitive configuration values",
        unavailable_status,
        unavailable_explanation
        or "Sensitive-value state is unavailable because the configuration state could not be determined.",
        (
            f"Sensitive values: unavailable ({unavailable_reason or 'configuration state could not be determined'}).",
            "Configuration values and parser details were not displayed.",
        ),
        "Provide a readable, valid configuration file and rerun the local audit.",
    )


def _mode_permissions(mode: int) -> tuple[str, str, str]:
    def format_triplet(bits: int) -> str:
        return "".join(
            (
                "r" if bits & 0o4 else "-",
                "w" if bits & 0o2 else "-",
                "x" if bits & 0o1 else "-",
            )
        )

    return (
        format_triplet((mode >> 6) & 0o7),
        format_triplet((mode >> 3) & 0o7),
        format_triplet(mode & 0o7),
    )


def _permission_result_for_platform(
    system_name: str,
    metadata: os.stat_result | None,
    issue: str | None,
    *,
    symlink_detected: bool = False,
) -> DiagnosticResult:
    title = "Sensitive configuration file permissions"
    if system_name != "Linux":
        evidence = [
            "POSIX permission and ownership auditing is unsupported on this platform; Windows ACLs were not inspected."
            if system_name == "Windows"
            else f"POSIX permission auditing is unsupported on {system_name or 'this platform'}.",
        ]
        if symlink_detected:
            evidence.append("Selected configuration path is a symbolic link; its target was not followed.")
        if issue is not None:
            evidence.append(f"Selected configuration metadata: unavailable ({issue}).")
        evidence.append(_REFERENCE_SCOPE_NOTE)
        return _result(
            "security.file_permissions",
            title,
            DiagnosticStatus.UNSUPPORTED,
            "No Windows ACL or non-Linux permission assessment is implemented.",
            tuple(evidence),
        )

    if symlink_detected:
        return _result(
            "security.file_permissions",
            title,
            DiagnosticStatus.WARNING,
            "The selected configuration path is a symbolic link; the target was not followed or inspected.",
            (
                "Symbolic link detected; target existence and permissions are unknown.",
                _REFERENCE_SCOPE_NOTE,
            ),
            "Review the link target and its access controls separately before using this configuration.",
        )

    if metadata is None:
        reason = issue or "metadata unavailable"
        return _result(
            "security.file_permissions",
            title,
            DiagnosticStatus.WARNING,
            "Configuration file permissions could not be assessed; this is not evidence that the file is secure.",
            (f"Selected configuration metadata: unavailable ({reason}).", _REFERENCE_SCOPE_NOTE),
            "Check that the selected path is an accessible regular file.",
        )

    mode = stat.S_IMODE(metadata.st_mode)
    owner_permissions, group_permissions, other_permissions = _mode_permissions(mode)
    group_bits = mode & 0o070
    other_bits = mode & 0o007
    group_or_other_access = bool(group_bits or other_bits)
    world_writable = bool(mode & stat.S_IWOTH)
    uid = getattr(metadata, "st_uid", None)
    gid = getattr(metadata, "st_gid", None)
    owner_group = (
        f"Owner UID: {uid}; group GID: {gid}."
        if isinstance(uid, int) and isinstance(gid, int)
        else "Owner/group IDs: unavailable."
    )
    evidence = [
        f"POSIX mode: {mode:#05o}.",
        f"Owner permissions: {owner_permissions}; group permissions: {group_permissions}; other permissions: {other_permissions}.",
        owner_group,
        (
            "Group or other access: detected."
            if group_or_other_access
            else "Group or other access: not detected."
        ),
        (
            "World-writable: yes."
            if world_writable
            else "World-writable: not detected."
        ),
        _REFERENCE_SCOPE_NOTE,
    ]
    if group_or_other_access:
        return _result(
            "security.file_permissions",
            title,
            DiagnosticStatus.WARNING,
            "The selected configuration file may be accessible to group or other users; review access under the deployment's policy.",
            tuple(evidence),
            "Review whether group/other access is necessary and restrict it according to local policy. No universal Fermah permission mode is assumed.",
        )
    return _result(
        "security.file_permissions",
        title,
        DiagnosticStatus.PASS,
        "No group or other POSIX permission bits were detected on the selected configuration file; this does not establish that the machine is secure.",
        tuple(evidence),
    )


def _lstat(path: Path) -> tuple[os.stat_result | None, str | None, bool]:
    try:
        metadata = path.lstat()
    except FileNotFoundError:
        return None, "file not found", False
    except PermissionError:
        return None, "permission denied", False
    except OSError as error:
        return None, type(error).__name__, False
    return metadata, None, stat.S_ISLNK(metadata.st_mode)


def audit_local_security(
    path: str | Path | None = None,
    *,
    configuration_results: tuple[DiagnosticResult, ...] | None = None,
) -> tuple[DiagnosticResult, ...]:
    """Audit config privacy and file metadata, reusing an optional parsed audit."""
    config_path = default_config_path() if path is None else Path(path).expanduser()
    system_name = platform.system()
    metadata, issue, is_symlink = _lstat(config_path)

    if is_symlink:
        sensitive_result = _sensitive_values_result(
            None,
            unavailable_reason="the selected path is a symbolic link and was not followed",
            unavailable_explanation=(
                "Sensitive-value state is unavailable because the selected "
                "configuration path is a symbolic link and was not followed."
            ),
        )
        permissions_result = _permission_result_for_platform(
            system_name,
            None,
            issue,
            symlink_detected=True,
        )
        return sensitive_result, permissions_result

    if metadata is None:
        if issue == "file not found":
            explanation = (
                "Sensitive-value state is unavailable because no configuration "
                "file was found at the selected path."
            )
        elif issue == "permission denied":
            explanation = (
                "Sensitive-value state is unavailable because access to the "
                "configuration file was denied."
            )
        else:
            explanation = (
                "Sensitive-value state is unavailable because configuration "
                "file metadata could not be read."
            )
        sensitive_result = _sensitive_values_result(
            None,
            unavailable_reason=issue,
            unavailable_explanation=explanation,
        )
        permissions_result = _permission_result_for_platform(
            system_name,
            None,
            issue,
        )
        return sensitive_result, permissions_result

    if not stat.S_ISREG(metadata.st_mode):
        sensitive_result = _sensitive_values_result(
            None,
            unavailable_reason="the selected path is not a regular file",
            unavailable_explanation=(
                "Sensitive-value state is unavailable because the selected "
                "path is not a regular file."
            ),
        )
        permissions_result = _permission_result_for_platform(
            system_name,
            None,
            "not a regular file",
        )
        return sensitive_result, permissions_result

    audit_results = (
        audit_configuration(config_path)
        if configuration_results is None
        else configuration_results
    )
    privacy_result = next(
        (item for item in audit_results if item.check_id == "config.privacy"),
        None,
    )
    if privacy_result is not None:
        sensitive_result = _sensitive_values_result(audit_results)
    else:
        file_result = next(
            (item for item in audit_results if item.check_id == "config.file"),
            None,
        )
        reason = (
            file_result.explanation
            if file_result is not None
            else "Configuration state could not be determined."
        )
        if file_result is not None and file_result.title == "TOML syntax":
            explanation = (
                "Sensitive-value state is unavailable because the configuration "
                "file is invalid TOML."
            )
        elif (
            file_result is not None
            and file_result.status is DiagnosticStatus.UNSUPPORTED
        ):
            explanation = (
                "Sensitive-value state is unavailable because TOML parsing is "
                "unsupported in this Python environment."
            )
        else:
            explanation = f"Sensitive-value state is unavailable. {reason}"
        sensitive_result = _sensitive_values_result(
            None,
            unavailable_reason=reason,
            unavailable_explanation=explanation,
            unavailable_status=(
                DiagnosticStatus.UNSUPPORTED
                if file_result is not None
                and file_result.status is DiagnosticStatus.UNSUPPORTED
                else DiagnosticStatus.WARNING
            ),
        )

    permissions_result = _permission_result_for_platform(
        system_name,
        metadata,
        None,
    )
    return sensitive_result, permissions_result
