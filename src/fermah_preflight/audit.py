"""Reusable in-process composition of the operator audit sections."""

from collections.abc import Callable
from pathlib import Path

from .diagnostics import (
    DiagnosticResult,
    DiagnosticRunner,
    DiagnosticStatus,
    audit_configuration,
    audit_local_security,
    check_cpu_inventory,
    check_cuda_versions,
    check_docker_cli,
    check_docker_compose,
    check_docker_context,
    check_docker_daemon,
    check_docker_otel_collectors,
    check_docker_security_and_runtimes,
    check_memory_inventory,
    check_nvidia_container_toolkit,
    check_nvidia_gpu_inventory,
    check_operating_system,
    check_otel_collector_binaries,
    check_python_runtime_version,
    check_storage_inventory,
    check_systemd_otel_services,
)
from .report import AuditSections


def build_system_inventory_runner() -> DiagnosticRunner:
    """Create the same ordered system checks used by scan and unified audit."""
    runner = DiagnosticRunner()
    runner.register("platform.operating_system", check_operating_system)
    runner.register("hardware.cpu_inventory", check_cpu_inventory)
    runner.register("hardware.memory_inventory", check_memory_inventory)
    runner.register("hardware.storage_inventory", check_storage_inventory)
    runner.register("hardware.nvidia_gpu_inventory", check_nvidia_gpu_inventory)
    runner.register("hardware.cuda_versions", check_cuda_versions)
    runner.register("container.docker_cli", check_docker_cli)
    runner.register("container.docker_daemon", check_docker_daemon)
    runner.register("container.docker_context", check_docker_context)
    runner.register(
        "container.docker_security_runtimes",
        check_docker_security_and_runtimes,
    )
    runner.register("container.nvidia_container_toolkit", check_nvidia_container_toolkit)
    runner.register("container.docker_compose", check_docker_compose)
    runner.register("telemetry.collector_tools", check_otel_collector_binaries)
    runner.register("telemetry.systemd_services", check_systemd_otel_services)
    runner.register("telemetry.docker_collectors", check_docker_otel_collectors)
    runner.register("runtime.python_version", check_python_runtime_version)
    return runner


def _failed_section_result(
    section_id: str,
    title: str,
    category: str,
    error: Exception,
) -> tuple[DiagnosticResult, ...]:
    return (
        DiagnosticResult(
            check_id=f"audit.{section_id}.execution",
            category=category,
            title=f"{title} section execution",
            status=DiagnosticStatus.FAIL,
            explanation="The diagnostic section did not complete.",
            evidence=(
                f"Section execution failed ({type(error).__name__}); diagnostic details were suppressed.",
            ),
            remediation="Review the local diagnostic environment and rerun the audit.",
        ),
    )


def _run_section(
    section_id: str,
    title: str,
    category: str,
    audit: Callable[[], tuple[DiagnosticResult, ...]],
) -> tuple[DiagnosticResult, ...]:
    try:
        return audit()
    except Exception as error:
        return _failed_section_result(section_id, title, category, error)


def run_system_inventory() -> tuple[DiagnosticResult, ...]:
    """Run the registered host and environment checks in-process."""
    return build_system_inventory_runner().run()


def run_unified_audit(
    config_path: str | Path | None = None,
) -> tuple[tuple[DiagnosticResult, ...], AuditSections]:
    """Collect system, configuration, and security results for the shared report."""
    system_results = _run_section(
        "system_inventory",
        "System inventory and environment diagnostics",
        "system",
        run_system_inventory,
    )
    configuration_results = _run_section(
        "configuration_audit",
        "Fermah configuration audit",
        "configuration",
        lambda: audit_configuration(config_path),
    )
    security_results = _run_section(
        "security_audit",
        "Local security audit",
        "security",
        lambda: audit_local_security(
            config_path,
            configuration_results=configuration_results,
        ),
    )
    sections: AuditSections = {
        "system_inventory": (
            "System inventory and environment diagnostics",
            system_results,
        ),
        "configuration_audit": (
            "Fermah configuration audit",
            configuration_results,
        ),
        "security_audit": (
            "Local security audit",
            security_results,
        ),
    }
    results = tuple(
        result
        for _, section_results in sections.values()
        for result in section_results
    )
    return results, sections
