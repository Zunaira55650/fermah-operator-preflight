# Development status

## Current state

- Repository scaffold and Python package metadata are in place.
- The diagnostic engine reports OS identity, CPU inventory, memory, system
  filesystem space, NVIDIA GPUs/drivers, CUDA versions, Docker/container
  tooling, and the active Python version.
- The `scan` CLI command runs these checks and clearly marks Windows as
  unsupported for complete target Ubuntu diagnostics.
- The separate `config-check [path]` command parses and audits a local TOML
  configuration without writing it, displaying values, contacting services,
  or affecting normal scans. It checks known optional fields conservatively
  and does not reject unknown fields.
- The separate `security-check [path]` command reports sensitive-value
  presence/empty summaries and selected configuration-file metadata. Linux
  POSIX permissions are audited conservatively; Windows ACLs are unsupported.
  Secret file locations are not guessed and referenced files are not opened.
- The `audit [--config path]` command combines system inventory, configuration,
  and local security diagnostics in-process. Each section retains its own
  checks and status counts; a failure in one section is reported without
  discarding results from the others.
- The standard-library local API provides `GET /api/health` and `POST
  /api/audit` and invokes that same in-process audit orchestrator. It binds
  only to `127.0.0.1`.
- The React/TypeScript dashboard polls API health and displays a validated
  unified audit report, including actual status counts and per-area check
  evidence. Values remain unassessed until a successful report is received.
- All four report-producing commands accept `--format text|json` and optional
  `--output <new-file>`. JSON
  uses report schema `1.0`; output creation is exclusive, so an existing path
  is never overwritten.
- CLI exit codes are 0 when a report is emitted without `FAIL` results, 1 for
  diagnostic failures or JSON serialization errors, and 2 for invalid
  arguments or output-file errors.
- The configuration audit uses `tomllib` on Python 3.11+ and the conditional
  `tomli` dependency on Python 3.10.
- Windows memory and storage measurements use native/system APIs. Linux memory,
  storage, and distribution identity use `/proc/meminfo`, root filesystem
  statistics, and `/etc/os-release`.
- Inventory values are not compared to Fermah hardware or software thresholds.
- NVIDIA inventory uses optional `nvidia-smi` and `nvcc` commands without a
  shell; the driver's CUDA version is reported separately from the installed
  CUDA Toolkit version.
- Docker diagnostics use read-only CLI commands with bounded timeouts, show
  context names only, and do not expose endpoints or modify Docker settings.
- Telemetry inventory reports `otelcol`/`otelcol-contrib` versions where
  available, Linux systemd units matching `otel`/`opentelemetry`, and running
  Docker containers identified by known Collector image names. Queries are
  read-only, bounded, and do not test telemetry connectivity. Windows systemd
  discovery is explicitly unsupported.
- Linux root filesystem measurements use `shutil.disk_usage`, the portable
  standard-library API, and memory formatting narrows optional byte counts
  before conversion.
- The Vite development server binds to `127.0.0.1` and proxies `/api` to the
  local Python API. No frontend packages beyond the existing project
  dependencies are required.

## Guardrails

- Do not present placeholder, guessed, or mock hardware values as real results.
- Do not infer Fermah APIs, operator requirements, or software compatibility
  rules; record authoritative sources before implementing checks.
- The official configuration pages were not fetched in the no-network
  implementation pass. The current auditor is limited to the field names and
  telemetry guidance provided in the Phase 5 request; it is not an authoritative
  full-schema or compatibility validator.
- Keep Linux/Ubuntu-only checks explicit and do not claim Windows can execute
  them.
- Keep the diagnostic engine usable independently of the CLI and dashboard.
- Treat JSON `PASS` as a check result only; readiness remains
  `NOT_ASSESSED` until verified requirements are implemented.
- Collector tooling, units, and containers are inventory signals only; do not
  infer that telemetry is configured or working from their presence.

## Next steps

1. Gather and document authoritative operator requirements and supported
   software versions.
2. Confirm those requirements before adding compatibility checks.
3. Implement and test further narrowly scoped checks against documented
   requirements.
4. Keep dashboard data bound to the versioned report; do not infer
   compatibility, security, or readiness from individual checks.

## Install and run

For operating-system prerequisites, clean installation commands, CLI usage,
dashboard startup, report interpretation, troubleshooting, and stopping both
services, follow the
[README installation and setup guide](README.md#install-on-ubuntu-from-a-supplied-wheel).
The README is the source of truth for the supported local ports and
environment-variable settings.

The project declares Python 3.10 or newer and the frontend lockfile specifies
the Node.js engine required by Vite. Windows testing validated the Python test
suite and frontend lint/build with Python 3.14.10, Node.js 26.13.0, and npm
11.20.0. The Python test suite also passed under Ubuntu 26.04.1 in WSL2 with
Python 3.14.4: 146 passed, 1 Windows-specific test skipped, and no failures.
This WSL2 result does not establish native Linux testing, native Ubuntu
support, or Fermah compatibility. Native Linux testing and Python 3.10 runtime
testing have not yet been completed.

Run frontend validation from `frontend/`:

```powershell
npm run build
npm run lint
```

## Structured reports

The JSON document for `scan`, `config-check`, and `security-check` contains `schema_version`, `command`, `generated_at`
(timezone-aware UTC in RFC 3339 form), `summary`, and `checks`. Summary
includes the total and counts for all four statuses plus a `NOT_ASSESSED`
readiness object. Each check has stable `check_id`, `category`, `title`,
`status`, `explanation`, `evidence`, and nullable `remediation` fields.
Warnings and unsupported checks remain in the output rather than being
silently omitted. The `audit` command preserves this schema and additively
provides a `sections` object keyed by `system_inventory`,
`configuration_audit`, and `security_audit`; each entry contains a title,
its own total/status counts, and its own full check objects. The checks are
also present in the existing top-level `checks` list, and the top-level
summary covers all sections.
