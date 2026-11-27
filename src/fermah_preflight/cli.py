import argparse
from collections.abc import Sequence
import errno
from pathlib import Path
import sys

from . import __version__
from .audit import build_system_inventory_runner, run_unified_audit
from .api_server import (
    DEFAULT_API_PORT,
    FrontendAssetsUnavailableError,
    serve_api,
    serve_dashboard,
)
from .diagnostics import (
    DiagnosticRunner,
    DiagnosticResult,
    DiagnosticStatus,
    audit_configuration,
    audit_local_security,
)
from .report import AuditSections, ReportCommand, format_json_report, format_report


def _parse_port(value: str) -> int:
    try:
        port = int(value)
    except ValueError as error:
        raise argparse.ArgumentTypeError("port must be an integer") from error
    if not 1 <= port <= 65535:
        raise argparse.ArgumentTypeError("port must be between 1 and 65535")
    return port


def _add_report_options(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--format",
        choices=("text", "json"),
        default="text",
        help="report format (default: text)",
    )
    parser.add_argument(
        "--output",
        type=Path,
        help="write the report to a new file without overwriting an existing file",
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="fermah-preflight",
        description="Local-first readiness tooling for Fermah Prover Operators.",
        epilog="The scan reports observed environment facts and does not establish operator readiness.",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"%(prog)s {__version__}",
    )
    subparsers = parser.add_subparsers(dest="command")
    scan_parser = subparsers.add_parser(
        "scan",
        help="inventory host OS, CPU, memory, storage, GPUs, Docker, and software",
        description="Run the available local environment diagnostics.",
    )
    _add_report_options(scan_parser)
    config_parser = subparsers.add_parser(
        "config-check",
        help="audit a local Prover Node TOML configuration",
        description=(
            "Audit the default local TOML configuration or an explicitly supplied file. "
            "Configuration values are not displayed."
        ),
    )
    config_parser.add_argument(
        "path",
        nargs="?",
        type=Path,
        help="TOML configuration path (defaults to ~/.fermah/config/prover-node-config.toml)",
    )
    _add_report_options(config_parser)
    security_parser = subparsers.add_parser(
        "security-check",
        help="audit local configuration privacy and file metadata",
        description=(
            "Audit sensitive-value summaries and selected configuration-file "
            "metadata without reading referenced secret files."
        ),
    )
    security_parser.add_argument(
        "path",
        nargs="?",
        type=Path,
        help="TOML configuration path (defaults to ~/.fermah/config/prover-node-config.toml)",
    )
    _add_report_options(security_parser)
    audit_parser = subparsers.add_parser(
        "audit",
        help="combine system, configuration, and local security audits",
        description=(
            "Run system inventory, configuration, and local security diagnostics "
            "in one report. Configuration values and local endpoints are not displayed."
        ),
    )
    audit_parser.add_argument(
        "--config",
        type=Path,
        help="TOML configuration path (defaults to ~/.fermah/config/prover-node-config.toml)",
    )
    _add_report_options(audit_parser)
    serve_parser = subparsers.add_parser(
        "serve",
        help="serve the local dashboard API on 127.0.0.1",
        description="Run the local-only dashboard API without exposing it to the network.",
    )
    serve_parser.add_argument(
        "--port",
        type=_parse_port,
        default=DEFAULT_API_PORT,
        help=f"loopback API port (default: {DEFAULT_API_PORT})",
    )
    dashboard_parser = subparsers.add_parser(
        "dashboard",
        help="serve the packaged dashboard and API on 127.0.0.1",
        description="Run the packaged local dashboard and API without exposing them to the network.",
    )
    dashboard_parser.add_argument(
        "--port",
        type=_parse_port,
        default=DEFAULT_API_PORT,
        help=f"loopback dashboard port (default: {DEFAULT_API_PORT})",
    )
    return parser


def _build_scan_runner() -> DiagnosticRunner:
    return build_system_inventory_runner()


def _emit_report(
    command: ReportCommand,
    args: argparse.Namespace,
    results: tuple[DiagnosticResult, ...],
    *,
    title: str | None = None,
    sections: AuditSections | None = None,
) -> int:
    try:
        report = (
            format_json_report(command, results, sections=sections)
            if args.format == "json"
            else format_report(
                results,
                title=title or "diagnostic scan",
                sections=sections,
            )
        )
    except (TypeError, ValueError) as error:
        print(
            f"error: could not serialize diagnostic report ({type(error).__name__})",
            file=sys.stderr,
        )
        return 1

    if args.output is None:
        print(report)
    else:
        try:
            with args.output.open("x", encoding="utf-8", newline="\n") as output_file:
                output_file.write(report)
                output_file.write("\n")
        except FileExistsError:
            print(
                f"error: refusing to overwrite existing report: {args.output}",
                file=sys.stderr,
            )
            return 2
        except (OSError, UnicodeError) as error:
            print(
                f"error: could not write report ({type(error).__name__})",
                file=sys.stderr,
            )
            return 2
        print(f"Report written to {args.output}", file=sys.stderr)

    return int(any(result.status is DiagnosticStatus.FAIL for result in results))


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command == "serve":
        try:
            serve_api(args.port)
        except OSError as error:
            print(
                f"error: could not start the loopback API ({type(error).__name__})",
                file=sys.stderr,
            )
            return 2
        return 0
    if args.command == "dashboard":
        try:
            serve_dashboard(args.port)
        except FrontendAssetsUnavailableError:
            print(
                "error: packaged frontend assets are missing; build the frontend "
                "before starting the dashboard",
                file=sys.stderr,
            )
            return 2
        except OSError as error:
            if error.errno == errno.EADDRINUSE:
                print(
                    f"error: dashboard port {args.port} is already in use",
                    file=sys.stderr,
                )
            else:
                print(
                    f"error: could not start the local dashboard "
                    f"({type(error).__name__})",
                    file=sys.stderr,
                )
            return 2
        return 0
    if args.command == "config-check":
        return _emit_report(
            "config-check",
            args,
            audit_configuration(args.path),
            title="configuration audit",
        )
    if args.command == "security-check":
        return _emit_report(
            "security-check",
            args,
            audit_local_security(args.path),
            title="local security audit",
        )
    if args.command == "audit":
        all_results, sections = run_unified_audit(args.config)
        return _emit_report(
            "audit",
            args,
            all_results,
            title="unified operator audit",
            sections=sections,
        )
    if args.command == "scan":
        return _emit_report("scan", args, _build_scan_runner().run())

    parser.print_help()
    return 0
