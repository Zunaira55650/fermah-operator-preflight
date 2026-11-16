"""Reusable diagnostic result types, checks, and runner."""

from .config_audit import audit_configuration, default_config_path
from .checks import (
    check_operating_system,
    check_python_runtime_version,
    check_system_architecture,
)
from .docker import (
    check_docker_cli,
    check_docker_compose,
    check_docker_context,
    check_docker_daemon,
    check_docker_security_and_runtimes,
    check_nvidia_container_toolkit,
)
from .host_inventory import (
    check_cpu_inventory,
    check_memory_inventory,
    check_storage_inventory,
)
from .model import DiagnosticResult, DiagnosticStatus
from .nvidia import check_cuda_versions, check_nvidia_gpu_inventory
from .runner import DiagnosticRunner
from .security_audit import audit_local_security
from .telemetry import (
    check_docker_otel_collectors,
    check_otel_collector_binaries,
    check_systemd_otel_services,
)

__all__ = [
    "DiagnosticResult",
    "DiagnosticRunner",
    "DiagnosticStatus",
    "audit_configuration",
    "audit_local_security",
    "check_cpu_inventory",
    "check_cuda_versions",
    "check_docker_cli",
    "check_docker_compose",
    "check_docker_context",
    "check_docker_daemon",
    "check_docker_otel_collectors",
    "check_docker_security_and_runtimes",
    "check_memory_inventory",
    "check_nvidia_gpu_inventory",
    "check_nvidia_container_toolkit",
    "check_operating_system",
    "check_otel_collector_binaries",
    "check_python_runtime_version",
    "check_storage_inventory",
    "check_system_architecture",
    "check_systemd_otel_services",
    "default_config_path",
]
