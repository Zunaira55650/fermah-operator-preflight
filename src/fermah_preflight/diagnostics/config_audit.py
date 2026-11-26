"""Local, privacy-preserving TOML configuration structure audit."""

import importlib
import io
import math
import os
import re
import stat
from pathlib import Path
from typing import BinaryIO, Protocol, cast

from .model import DiagnosticResult, DiagnosticStatus

MAX_CONFIG_FILE_BYTES = 1_048_576

_SENSITIVE_KEY_PATTERN = re.compile(
    r"(?:secret|private|password|passwd|token|credential|mnemonic|seed|"
    r"authorization|api[_-]?key|access[_-]?key|refresh[_-]?token|"
    r"signing[_-]?key|encryption[_-]?key|session[_-]?key|machine[_-]?key|"
    r"(?:^|[_-])key$|key[_-]?(?:material|contents|data|bytes))",
    re.IGNORECASE,
)
_RESOURCE_KEY_PATTERN = re.compile(
    r"(?:cpu|ram|memory|ssd|storage|gpu|vram|core|count|capacity|size|gib|gb|tib|tb)",
    re.IGNORECASE,
)
_NUMERIC_TEXT_PATTERN = re.compile(
    r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?"
)
_TOML_LOCATION_PATTERN = re.compile(r"line\s+(\d+)(?:,\s*column\s+(\d+))?", re.IGNORECASE)


class _TomlParser(Protocol):
    def load(self, file: BinaryIO) -> dict[str, object]: ...


class _ConfigFileRejected(Exception):
    def __init__(self, explanation: str) -> None:
        super().__init__(explanation)
        self.explanation = explanation


def default_config_path() -> Path:
    """Return the default local Prover Node TOML path."""
    return Path.home() / ".fermah" / "config" / "prover-node-config.toml"


def _get_toml_parser() -> _TomlParser | None:
    """Prefer tomllib and fall back to the conditional Python 3.10 tomli dependency."""
    try:
        parser_module = importlib.import_module("tomllib")
    except ModuleNotFoundError as error:
        if error.name != "tomllib":
            raise
        try:
            parser_module = importlib.import_module("tomli")
        except ModuleNotFoundError as fallback_error:
            if fallback_error.name != "tomli":
                raise
            return None
    return cast(_TomlParser, parser_module)


def _read_config_bytes(config_path: Path) -> bytes:
    metadata = config_path.lstat()
    if stat.S_ISLNK(metadata.st_mode):
        raise _ConfigFileRejected(
            "The selected configuration path is a symbolic link; "
            "its target was not read or inspected."
        )
    if not stat.S_ISREG(metadata.st_mode):
        raise _ConfigFileRejected(
            "The selected configuration path is not a regular file; it was not read."
        )
    if metadata.st_size > MAX_CONFIG_FILE_BYTES:
        raise _ConfigFileRejected(
            "The configuration file exceeds the 1 MiB audit limit; "
            "its contents were not read."
        )

    flags = os.O_RDONLY | getattr(os, "O_BINARY", 0)
    flags |= getattr(os, "O_NONBLOCK", 0)
    flags |= getattr(os, "O_NOFOLLOW", 0)
    descriptor = os.open(config_path, flags)
    try:
        config_file = os.fdopen(descriptor, "rb")
    except OSError:
        os.close(descriptor)
        raise

    with config_file:
        current_metadata = config_path.lstat()
        if stat.S_ISLNK(current_metadata.st_mode):
            raise _ConfigFileRejected(
                "The selected configuration path is a symbolic link; "
                "its target was not read or inspected."
            )
        opened_metadata = os.fstat(config_file.fileno())
        if not stat.S_ISREG(opened_metadata.st_mode):
            raise _ConfigFileRejected(
                "The selected configuration path is not a regular file; it was not read."
            )
        if not os.path.samestat(metadata, opened_metadata):
            raise _ConfigFileRejected(
                "The selected configuration file changed before it could be read; "
                "its contents were not read."
            )
        if opened_metadata.st_size > MAX_CONFIG_FILE_BYTES:
            raise _ConfigFileRejected(
                "The configuration file exceeds the 1 MiB audit limit; "
                "its contents were not read."
            )
        contents = config_file.read(MAX_CONFIG_FILE_BYTES + 1)

    if len(contents) > MAX_CONFIG_FILE_BYTES:
        raise _ConfigFileRejected(
            "The configuration file exceeds the 1 MiB audit limit; "
            "its contents were not read."
        )
    return contents


def _file_label(path: Path) -> str:
    return path.name or "configuration file"


def _syntax_location(error: ValueError) -> str:
    line = getattr(error, "lineno", None)
    column = getattr(error, "colno", None)
    if not isinstance(line, int):
        match = _TOML_LOCATION_PATTERN.search(str(error))
        if match is not None:
            line = int(match.group(1))
            if match.group(2) is not None:
                column = int(match.group(2))
    if isinstance(line, int) and isinstance(column, int):
        return f"line {line}, column {column}"
    if isinstance(line, int):
        return f"line {line}"
    return "location unavailable"


def _file_result(
    status: DiagnosticStatus,
    title: str,
    explanation: str,
    path: Path,
    evidence: tuple[str, ...],
    remediation: str | None = None,
) -> DiagnosticResult:
    return DiagnosticResult(
        check_id="config.file",
        category="configuration",
        title=title,
        status=status,
        explanation=explanation,
        evidence=(f"Configuration file: {_file_label(path)}", *evidence),
        remediation=remediation,
    )


def _sensitive_key(key: str) -> bool:
    return bool(_SENSITIVE_KEY_PATTERN.search(key))


def _safe_path(parts: tuple[str, ...]) -> str:
    return ".".join(
        "[redacted]" if _sensitive_key(part) else part
        for part in parts
    )


def _sensitive_value_counts(value: object) -> tuple[int, int]:
    present = 0
    empty = 0
    if isinstance(value, dict):
        for key, child in value.items():
            if isinstance(key, str) and _sensitive_key(key):
                if child is None or child == "" or child == [] or child == {}:
                    empty += 1
                else:
                    present += 1
            else:
                child_present, child_empty = _sensitive_value_counts(child)
                present += child_present
                empty += child_empty
    elif isinstance(value, list):
        for child in value:
            child_present, child_empty = _sensitive_value_counts(child)
            present += child_present
            empty += child_empty
    return present, empty


def _add_issue(
    issues: list[str],
    path: tuple[str, ...],
    message: str,
) -> None:
    issues.append(f"{_safe_path(path)}: {message}")


def _expect_table(
    document: dict[str, object],
    key: str,
    issues: list[str],
) -> dict[str, object] | None:
    if key not in document:
        return None
    value = document[key]
    if not isinstance(value, dict):
        _add_issue(issues, (key,), "expected a TOML table.")
        return None
    return value


def _expect_string_field(
    table: dict[str, object],
    key: str,
    path: tuple[str, ...],
    issues: list[str],
) -> None:
    if key not in table:
        return
    value = table[key]
    if not isinstance(value, str):
        _add_issue(issues, (*path, key), "expected a string.")
    elif not value.strip():
        _add_issue(issues, (*path, key), "must not be empty.")


def _positive_number(value: object) -> bool:
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(value)
        and value > 0
    )


def _is_numeric_text(value: str) -> bool:
    return bool(_NUMERIC_TEXT_PATTERN.fullmatch(value.strip()))


def _validate_machine_and_zksync(
    document: dict[str, object],
) -> list[str]:
    issues: list[str] = []
    machine = _expect_table(document, "prover_node_machine", issues)
    if machine is not None:
        for key in machine:
            normalized = key.casefold().replace("-", "_")
            if (
                normalized in {"name", "machine_name", "endpoint", "endpoint_url", "machine_url"}
                or normalized.endswith(("_endpoint", "_endpoint_url"))
            ):
                _expect_string_field(machine, key, ("prover_node_machine",), issues)

    keystore = _expect_table(document, "keystore", issues)
    if keystore is not None:
        _expect_string_field(keystore, "key_name", ("keystore",), issues)

    _expect_table(document, "contracts", issues)
    zksync = _expect_table(document, "zksync", issues)
    if zksync is not None:
        _expect_string_field(zksync, "root_path", ("zksync",), issues)
        _expect_string_field(zksync, "storage_bucket", ("zksync",), issues)
        _validate_cp_tables(zksync, ("zksync",), issues)
    return issues


def _validate_cp_tables(
    table: dict[str, object],
    path: tuple[str, ...],
    issues: list[str],
) -> None:
    for key, value in table.items():
        child_path = (*path, key)
        if key.casefold() == "cp":
            if not isinstance(value, dict):
                _add_issue(issues, child_path, "expected a TOML table for CP prover mode.")
                continue
            if "num_workers" in value:
                workers = value["num_workers"]
                if not isinstance(workers, int) or isinstance(workers, bool) or workers <= 0:
                    _add_issue(
                        issues,
                        (*child_path, "num_workers"),
                        "expected a positive integer.",
                    )
            if "max_gpu_vram_allocation" in value:
                if not _positive_number(value["max_gpu_vram_allocation"]):
                    _add_issue(
                        issues,
                        (*child_path, "max_gpu_vram_allocation"),
                        "expected a positive finite number.",
                    )
        elif isinstance(value, dict):
            _validate_cp_tables(value, child_path, issues)


def _validate_resource_description(
    value: object,
    path: tuple[str, ...],
    issues: list[str],
    *,
    top_level: bool = False,
) -> None:
    if isinstance(value, bool):
        if top_level:
            _add_issue(
                issues,
                path,
                "expected a resource description or positive quantity, not a boolean.",
            )
        return
    if isinstance(value, (int, float)):
        if not _positive_number(value):
            _add_issue(issues, path, "numeric resource values must be positive and finite.")
        return
    if isinstance(value, str):
        if not value.strip():
            _add_issue(issues, path, "resource descriptions must not be empty.")
        elif _is_numeric_text(value) and not _positive_number(float(value)):
            _add_issue(issues, path, "numeric resource values must be positive and finite.")
        return
    if isinstance(value, dict):
        for key, child in value.items():
            child_path = (*path, key)
            if (
                _RESOURCE_KEY_PATTERN.search(key)
                or isinstance(child, (dict, list, int, float))
            ):
                _validate_resource_description(child, child_path, issues)
        return
    if isinstance(value, list):
        for index, child in enumerate(value):
            if isinstance(child, (dict, list, int, float)):
                _validate_resource_description(child, (*path, str(index)), issues)
            elif isinstance(child, str) and not child.strip():
                _add_issue(issues, (*path, str(index)), "resource descriptions must not be empty.")
        return
    _add_issue(issues, path, "expected a resource description or positive quantity.")


def _validate_hardware(document: dict[str, object]) -> list[str]:
    issues: list[str] = []
    hardware = _expect_table(document, "hardware", issues)
    if hardware is not None:
        for key, value in hardware.items():
            if _RESOURCE_KEY_PATTERN.search(key):
                _validate_resource_description(
                    value,
                    ("hardware", key),
                    issues,
                    top_level=True,
                )
            elif isinstance(value, dict):
                for child_key, child_value in value.items():
                    if _RESOURCE_KEY_PATTERN.search(child_key):
                        _validate_resource_description(
                            child_value,
                            ("hardware", key, child_key),
                            issues,
                            top_level=True,
                        )
    return issues


def _is_positive_interval(value: object) -> bool:
    return _positive_number(value)


def _layers_include_logs(value: object, key: str | None = None) -> bool:
    if key is not None and key.casefold() == "logs":
        if value is not False and value is not None and value != "" and value != 0:
            return True
    if isinstance(value, str):
        tokens = re.split(r"[^a-z0-9]+", value.casefold())
        return "logs" in tokens
    if isinstance(value, dict):
        return any(
            _layers_include_logs(child, child_key)
            for child_key, child in value.items()
            if isinstance(child_key, str)
        )
    if isinstance(value, list):
        return any(_layers_include_logs(child) for child in value)
    return False


def _valid_layers(value: object) -> bool:
    if isinstance(value, str):
        return bool(value.strip())
    if isinstance(value, list):
        return bool(value) and all(
            isinstance(item, str) and item.strip()
            for item in value
        )
    if isinstance(value, dict):
        return bool(value) and all(
            isinstance(key, str) and isinstance(item, (bool, str, dict, list))
            for key, item in value.items()
        )
    return False


def _valid_mode(value: object) -> bool:
    if isinstance(value, str):
        return bool(value.strip())
    if isinstance(value, list):
        return bool(value) and all(isinstance(item, (str, dict)) for item in value)
    return isinstance(value, dict) and bool(value)


def _validate_export_endpoints(
    table: dict[str, object],
    path: tuple[str, ...],
    issues: list[str],
) -> None:
    for key, value in table.items():
        normalized = key.casefold().replace("-", "_")
        if "endpoint" in normalized or normalized == "url" or normalized.endswith("_url"):
            if not isinstance(value, str):
                _add_issue(issues, (*path, key), "expected a string endpoint.")
            elif not value.strip():
                _add_issue(issues, (*path, key), "endpoint must not be empty.")
        elif isinstance(value, dict):
            _validate_export_endpoints(value, (*path, key), issues)


def _validate_telemetry(document: dict[str, object]) -> tuple[list[str], list[str]]:
    issues: list[str] = []
    notes: list[str] = [
        "Documentation note: configuration and telemetry references use different mode representations; string, array, and table forms are accepted.",
        "Telemetry documentation recommends metrics and traces without logs.",
    ]
    telemetry = _expect_table(document, "telemetry", issues)
    if telemetry is None:
        if "telemetry" not in document:
            notes.insert(0, "Telemetry section is not configured; its fields are optional.")
            notes.append("Logs inclusion: unknown because telemetry.layers is not configured.")
        return issues, notes

    if "interval" in telemetry and not _is_positive_interval(telemetry["interval"]):
        _add_issue(
            issues,
            ("telemetry", "interval"),
            "expected a positive finite numeric interval.",
        )

    layers_present = "layers" in telemetry
    if layers_present and not _valid_layers(telemetry["layers"]):
        _add_issue(
            issues,
            ("telemetry", "layers"),
            "expected a non-empty string, an array of strings, or a layer table.",
        )
    if layers_present and _valid_layers(telemetry["layers"]):
        if _layers_include_logs(telemetry["layers"]):
            notes.append(
                "Logs inclusion: detected; consider removing logs because dedicated telemetry guidance recommends metrics and traces without logs."
            )
        else:
            notes.append("Logs inclusion: not detected in telemetry.layers.")
    else:
        notes.append("Logs inclusion: unknown because telemetry.layers is not configured.")

    if "mode" in telemetry and not _valid_mode(telemetry["mode"]):
        _add_issue(
            issues,
            ("telemetry", "mode"),
            "expected a string, array, or table; both documented representations are accepted.",
        )

    if "export" in telemetry:
        export = telemetry["export"]
        if not isinstance(export, dict):
            _add_issue(issues, ("telemetry", "export"), "expected a TOML table.")
        else:
            _validate_export_endpoints(export, ("telemetry", "export"), issues)
    return issues, notes


def _validation_result(
    check_id: str,
    title: str,
    issues: list[str],
    success_evidence: tuple[str, ...],
    explanation: str,
    remediation: str,
) -> DiagnosticResult:
    if issues:
        return DiagnosticResult(
            check_id=check_id,
            category="configuration",
            title=title,
            status=DiagnosticStatus.FAIL,
            explanation=explanation,
            evidence=tuple(issues),
            remediation=remediation,
        )
    return DiagnosticResult(
        check_id=check_id,
        category="configuration",
        title=title,
        status=DiagnosticStatus.PASS,
        explanation=explanation,
        evidence=success_evidence,
    )


def audit_configuration(
    path: str | Path | None = None,
) -> tuple[DiagnosticResult, ...]:
    """Parse and audit a local Prover Node config without displaying field values."""
    config_path = default_config_path() if path is None else Path(path).expanduser()
    parser = _get_toml_parser()
    if parser is None:
        return (
            _file_result(
                DiagnosticStatus.UNSUPPORTED,
                "Configuration file",
                "TOML parsing is unavailable in this Python environment.",
                config_path,
                ("The Python 3.10 compatibility parser is not installed.",),
                "Install the project's declared TOML compatibility dependency.",
            ),
        )

    try:
        document = parser.load(io.BytesIO(_read_config_bytes(config_path)))
    except _ConfigFileRejected as error:
        return (
            _file_result(
                DiagnosticStatus.WARNING,
                "Configuration file",
                error.explanation,
                config_path,
                ("Configuration contents were not displayed.",),
                "Select a readable regular TOML file no larger than 1 MiB.",
            ),
        )
    except FileNotFoundError:
        return (
            _file_result(
                DiagnosticStatus.WARNING,
                "Configuration file",
                "No configuration file was found at the selected path.",
                config_path,
                ("No file was created or modified.",),
                "Provide an existing TOML configuration file or create one using Fermah's official guidance.",
            ),
        )
    except PermissionError:
        return (
            _file_result(
                DiagnosticStatus.WARNING,
                "Configuration file",
                "The configuration file could not be read because access was denied.",
                config_path,
                ("Configuration contents were not displayed.",),
                "Check read permissions for the selected file.",
            ),
        )
    except OSError as error:
        return (
            _file_result(
                DiagnosticStatus.WARNING,
                "Configuration file",
                "The configuration file could not be opened.",
                config_path,
                (f"Read error: {type(error).__name__}.",),
                "Check that the path identifies a readable regular file.",
            ),
        )
    except (ValueError, UnicodeError) as error:
        location = _syntax_location(error)
        return (
            _file_result(
                DiagnosticStatus.FAIL,
                "TOML syntax",
                "The configuration file is not valid TOML.",
                config_path,
                (
                    f"TOML syntax error at {location}.",
                    "Parser details were suppressed to avoid exposing configuration values.",
                ),
                "Correct the TOML syntax at the reported location and rerun the audit.",
            ),
        )

    file_result = _file_result(
        DiagnosticStatus.PASS,
        "Configuration file",
        "The selected file was read and parsed as TOML.",
        config_path,
        ("Configuration values are not displayed.",),
    )
    structure_issues = _validate_machine_and_zksync(document)
    structure_result = _validation_result(
        "config.structure",
        "Configuration structure",
        structure_issues,
        (
            "Known sections and fields have valid types where present.",
            "Unknown fields are not rejected because the documented schema is incomplete.",
        ),
        "Structural validation checks known optional fields only; it does not establish Fermah compatibility.",
        "Correct the listed field types. Unknown fields may remain and are not evaluated.",
    )
    hardware_issues = _validate_hardware(document)
    if "hardware" not in document:
        hardware_evidence = (
            "Hardware section is not present; its resource fields are optional.",
            "No hardware claims were audited or compared with the host.",
        )
    else:
        hardware_evidence = (
            "Hardware descriptions and numeric resource claims have valid types; numeric quantities are positive where provided.",
            "Configuration claims are not compared with or proof of actual host capabilities.",
        )
    hardware_result = _validation_result(
        "config.hardware",
        "Hardware claims",
        hardware_issues,
        hardware_evidence,
        "Hardware fields are checked for structure and positive numeric values only; no minimum thresholds are applied.",
        "Correct the listed hardware field type or positive-value issue; the auditor does not modify claims.",
    )
    telemetry_issues, telemetry_notes = _validate_telemetry(document)
    telemetry_status = (
        DiagnosticStatus.FAIL
        if telemetry_issues
        else DiagnosticStatus.WARNING
        if any("Logs inclusion: detected" in note for note in telemetry_notes)
        else DiagnosticStatus.PASS
    )
    telemetry_result = DiagnosticResult(
        check_id="config.telemetry",
        category="configuration",
        title="Telemetry configuration",
        status=telemetry_status,
        explanation=(
            "Telemetry structure is audited locally only. No telemetry connection "
            "is attempted, and the documented mode discrepancy is not treated as an error."
        ),
        evidence=tuple(telemetry_issues + telemetry_notes),
        remediation=(
            "Consider disabling log export while retaining metrics and traces."
            if telemetry_status is DiagnosticStatus.WARNING
            else "Correct the listed telemetry field types or values."
            if telemetry_issues
            else None
        ),
    )
    sensitive_present, sensitive_empty = _sensitive_value_counts(document)
    privacy_result = DiagnosticResult(
        check_id="config.privacy",
        category="configuration",
        title="Sensitive values",
        status=DiagnosticStatus.PASS,
        explanation="Sensitive values are never included in diagnostic evidence.",
        evidence=(
            f"Sensitive values present: {sensitive_present}; empty sensitive fields: {sensitive_empty}.",
            "Sensitive key names and values are redacted; other configuration values are not displayed.",
        ),
    )
    return (
        file_result,
        structure_result,
        hardware_result,
        telemetry_result,
        privacy_result,
    )
