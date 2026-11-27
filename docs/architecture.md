# Architecture

## Current structure

- `src/fermah_preflight/` is the Python application package.
- `src/fermah_preflight/cli.py` is the command-line adapter. The `scan`
  subcommand runs available diagnostics; `audit` composes that scan with
  configuration and local security audits in-process.
- `src/fermah_preflight/audit.py` is the shared in-process audit orchestrator
  used by both the CLI and API.
- `src/fermah_preflight/api_server.py` exposes the health and audit routes
  using Python's standard-library HTTP server, bound exclusively to loopback.
- `src/fermah_preflight/diagnostics/model.py` defines immutable, structured
  results and statuses.
- `src/fermah_preflight/diagnostics/runner.py` registers and runs checks.
- `src/fermah_preflight/diagnostics/checks.py` contains host OS, release, Linux
  distribution, and Python runtime detection.
- `src/fermah_preflight/diagnostics/host_inventory.py` contains CPU, memory,
  and system-filesystem inventory using standard-library APIs.
- `src/fermah_preflight/diagnostics/nvidia.py` discovers NVIDIA GPUs and
  separately queries driver-reported CUDA and installed Toolkit versions.
- `src/fermah_preflight/diagnostics/docker.py` inspects Docker CLI/daemon,
  contexts, security options, runtimes, NVIDIA Container Toolkit, and Compose
  without changing configuration or exposing endpoints.
- `src/fermah_preflight/diagnostics/telemetry.py` inventories Collector CLI
  versions, matching Linux systemd services, and running Docker Collector
  images without contacting telemetry endpoints or changing services.
- `src/fermah_preflight/diagnostics/config_audit.py` reads a selected Prover
  Node TOML file, checks known optional fields, and emits privacy-preserving
  configuration results. It does not participate in the normal `scan`.
- `src/fermah_preflight/diagnostics/security_audit.py` reuses the config
  auditor's recursive sensitive-key summary and inspects metadata only for the
  selected configuration file. It does not infer or follow secret-file paths.
- `src/fermah_preflight/report.py` formats text and builds/serializes the
  versioned JSON report shared by all commands. Unified audit reports retain
  the shared top-level summary and checks and add section-local summaries and
  checks.
- `frontend/src/api.ts` validates health and report responses at runtime;
  `frontend/src/App.tsx` maps actual checks into the dashboard areas.
- `frontend/vite.config.ts` binds Vite to loopback and proxies `/api` to the
  configurable local API port.
- `tests/` contains focused model, runner, check, and CLI tests.
- `docs/` records requirements, architecture, and security decisions.

## Intended boundaries

The diagnostic engine owns platform-aware checks and structured results. The
CLI handles arguments and renders results, not checks. The React/TypeScript
dashboard is a presentation layer and consumes the versioned report through a
local API; it contains no diagnostic logic. Both API and CLI call the same
orchestrator and do not invoke the project's CLI through subprocesses.

The CLI's `config-check [path]` invokes the configuration auditor independently.
The separate `security-check [path]` reports sensitive-value presence/empty
counts and metadata for only the selected configuration file. The default file
is `~/.fermah/config/prover-node-config.toml`; an explicit path overrides it.
Parsing is read-only and uses `tomllib`, with `tomli` as a Python 3.10
compatibility dependency. Unknown fields are preserved/ignored rather than
rejected because the available schema reference is incomplete. The audit
validates only selected structures and types; it does not establish
configuration compatibility or start a node. Secret-file paths are not
inferred from aliases, data paths, or unknown fields.
For `telemetry.layers`, non-empty string arrays and non-empty tables are
accepted; empty arrays and tables fail validation because they declare no
layers. No particular layer names or Fermah compatibility properties are
assumed.

The current checks report only observed host facts. Linux distribution
identity is parsed from `/etc/os-release` but does not validate Ubuntu
compatibility. CPU, memory, storage, GPU, CUDA, and Python values are not
compared to undocumented Fermah requirements. Configuration claims are not
compared with host capabilities. NVIDIA and Docker tools are optional; their
absence is not evidence that hardware, drivers, or a daemon are absent. The
report explicitly does not establish complete operator readiness.

## Local API contract

Run the API-only server with `python -m fermah_preflight serve --port 8765`.
Run the packaged dashboard and API together with
`python -m fermah_preflight dashboard --port 8765`. Both commands use the same
standard-library server, accept a configurable port, and bind only to
`127.0.0.1`. The packaged dashboard command serves the frontend built into the
Python package; Node.js is needed only for development or release builds. The
API provides:

- `GET /api/health`: a minimal local health response.
- `POST /api/audit`: accepts only the empty JSON object `{}` and returns the
  existing unified audit report with schema version `1.0`.
- `GET /` and packaged asset paths: served only by the `dashboard` command.

The API uses the same `run_unified_audit()` function as the CLI. The HTTP
request does not accept a configuration path, shell command, or arbitrary
options; configuration checks use the standard default path. Request bodies
are size-limited, malformed or unexpected requests are rejected, and only one
audit can run at a time (concurrent audits receive `409`). Active connection
handlers are capped at 32 and use a five-second socket timeout; stalled
connections are closed. Unexpected
exceptions produce a generic error response; server logs include the
exception type but not its message.

Vite runs on `127.0.0.1:5173` and proxies `/api` to
`http://127.0.0.1:<FERMAH_PREFLIGHT_API_PORT>` (default port `8765`). The API
validates loopback `Host` values and preserves the exact Vite development
origins `http://127.0.0.1:5173` and `http://localhost:5173`. In dashboard mode,
it additionally accepts only the exact same-origin HTTP Origin matching the
validated loopback Host and configured port. It does not enable wildcard
CORS. Both modes are local interfaces, not remotely accessible services or a
deployment architecture.

## Report contract

All report-producing CLI commands accept `--format text|json`; text remains
the default. The `serve` command does not produce a report. JSON
schema version `1.0` has these top-level fields:

- `schema_version`: stable schema identifier.
- `command`: `scan`, `config-check`, `security-check`, or `audit`.
- `generated_at`: timezone-aware UTC timestamp with a `Z` suffix.
- `summary`: `total_checks`, counts for `PASS`, `WARNING`, `FAIL`, and
  `UNSUPPORTED`, and a readiness object whose status is `NOT_ASSESSED`.
- `checks`: ordered check objects with `check_id`, `category`, `title`,
  `status`, `explanation`, `evidence`, and `remediation` (`null` when absent).

For `audit` only, an additive `sections` object is keyed by
`system_inventory`, `configuration_audit`, and `security_audit`. Each section
contains a `title`, a `summary` with `total_checks` and all four status counts,
and its own ordered full `checks` array. The top-level `checks` and `summary`
remain the aggregate across all sections, preserving the existing check
representation. Section execution errors are represented by a `FAIL` check
whose evidence names only the exception type; diagnostic details are
suppressed, and the other sections continue.

`WARNING` can mean a measurement is unavailable or that a caution was found;
the check explanation/evidence supplies the distinction. `UNSUPPORTED` is
explicit and is never represented as a successful measurement. The schema
preserves each diagnostic result and does not infer a machine-readiness score.

`--output` creates a report only at the explicitly supplied path. Creation is
exclusive: an existing file is not overwritten, and parent directories are
not created automatically.

Shape sketch below uses placeholders and is not a scan result; real command
output populates `total_checks`, status counts, and each check:

```json
{
  "schema_version": "1.0",
  "command": "<scan-config-check-security-check-or-audit>",
  "generated_at": "<UTC timestamp ending in Z>",
  "summary": {
    "total_checks": 0,
    "status_counts": {
      "PASS": 0,
      "WARNING": 0,
      "FAIL": 0,
      "UNSUPPORTED": 0
    },
    "readiness": {
      "status": "NOT_ASSESSED",
      "explanation": "No complete, verified operator requirements are evaluated by these checks."
    }
  },
  "checks": [],
  "sections": {
    "system_inventory": {
      "title": "System inventory and environment diagnostics",
      "summary": {
        "total_checks": 0,
        "status_counts": {
          "PASS": 0,
          "WARNING": 0,
          "FAIL": 0,
          "UNSUPPORTED": 0
        }
      },
      "checks": []
    }
  }
}
```

The `sections` member appears only for `audit`; the sketch includes only one
section to illustrate its structure.

The HTTP API returns the same serialized `audit` document; it does not add a
separate API-specific report schema. Runtime frontend validation checks the
schema version, required section/check shapes, status values, and consistency
between check data and summary counts. Invalid responses are shown as errors
rather than converted into sample data.

## Platform handling

Checks that require Linux/Ubuntu must detect and report an unsupported
environment rather than substituting Windows values or implying a successful
check. Platform-specific behavior should be explicit and testable.

## Telemetry inventory boundaries

The telemetry checks run `otelcol --version` and
`otelcol-contrib --version` only when those executables are present. On Linux,
systemd discovery queries service units read-only and reports only matching
unit names and active states. Docker inventory queries running image names,
counts only known OpenTelemetry Collector image identities, and does not
display image names or container metadata. Missing tools, failed queries, and
unsupported systemd environments remain distinguishable in each check's
status and evidence. These observations do not test endpoint connectivity or
establish that telemetry is working. Diagnostic subprocess output is captured
with a one-MiB combined stdout/stderr limit and an eight-second timeout;
oversized output is treated as unavailable rather than parsed partially.

The unified audit parses the selected configuration once and reuses the
resulting sanitized diagnostic snapshot in the security section. File metadata
is still checked separately without following symbolic links.
