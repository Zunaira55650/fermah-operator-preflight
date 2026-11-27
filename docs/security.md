# Security

## Initial posture

This project is intended to be local-first. The current scan reads OS
identity, CPU and memory information, system filesystem statistics, NVIDIA
GPU/driver output, CUDA version information, Docker context names and server
inventory, and Python runtime version. It performs no credential access or
configuration changes. NVIDIA and Docker utilities are run without a shell
and with timeouts. Docker endpoint details and raw error output are not
reported. The results are environment diagnostics, not a security assessment
or complete operator readiness determination.

Telemetry inventory invokes only bounded `--version`, `systemctl
list-units`, and Docker `ps --format` queries with `shell=False`, an eight-second
timeout, and a one-MiB combined stdout/stderr capture limit. Oversized output
is discarded and reported as unavailable. Docker
inventory reads image references only for local matching and reports a count;
it never prints image references, container metadata, labels, environment
variables, credentials, or error output. Systemd results include only
validated unit names and active states. No service or container is started,
stopped, or changed, and no telemetry endpoint is contacted or sent test data.

The separate `config-check` command reads only the selected TOML file and
never writes it, contacts Fermah, or executes configured commands. It does
not print configuration values; sensitive-key names in validation paths are
redacted, and sensitive fields are summarized only as present/empty counts.
Parser error text and raw configuration content are suppressed. Treat report
output and configuration filenames as local diagnostic data.

The separate `security-check [path]` command reuses the recursive sensitive-key
detector and emits only present/empty counts or an unavailable state; it never
includes sensitive values or key names. It checks metadata for the selected
(explicit or default) configuration file only. On Linux, it reports POSIX
permission bits and numeric UID/GID, flags group/other access and world-writable
mode, and provides review guidance without changing permissions. This is not a
universal Fermah permission policy or a claim that the machine is secure. On
Windows, POSIX permission auditing is `UNSUPPORTED`; Windows ACLs are not
inferred from `st_mode`.

The current audited configuration fields do not positively identify a keystore
or machine-secret file path. The security audit does not guess paths,
recursively search the home directory, inspect unknown path-like fields, or
read referenced secret files. The selected config path is checked with
non-following metadata (`lstat`). Only regular files no larger than 1 MiB are
read; symbolic links and other special files are rejected before their
contents are read. A symbolic-link target is not parsed or inspected. These
checks apply to standalone configuration/security commands and the unified
audit. No file contents other than the selected TOML configuration are read.

The unified `audit [--config path]` command invokes the same system inventory,
configuration, and security diagnostic functions in-process. It does not call
the project's CLI through subprocesses. Configuration and security checks
continue to use recursive sensitive-value redaction; endpoint values and
Docker endpoint details are not emitted. A missing config produces explicit
configuration/security results while retaining system inventory. If a whole
section raises an exception, the report includes a `FAIL` result naming only
the exception type and continues with the remaining sections.

The shared JSON serializer includes only structured diagnostic fields,
summary counts, command name (`scan`, `config-check`, `security-check`, or `audit`),
schema version, and UTC timestamp. It does not
serialize configuration objects or raw command output. The configuration
auditor's recursive sensitive-key redaction applies before results reach
either text or JSON reporting. `audit` adds per-section copies of those same
sanitized check objects while retaining the aggregate fields. Reports are
printed by default; `--output` requires an explicit path and opens it in
exclusive-create mode; an existing report is never replaced.

## Local API and dashboard

The `serve --port <port>` command starts the API-only server, while
`dashboard --port <port>` starts the API with packaged frontend files. Both use
the Python standard library, bind to `127.0.0.1` only, and have no option to
bind to a non-loopback interface.
`GET /api/health` exposes only a basic health state. `POST /api/audit` accepts
only `{}` and runs the shared audit orchestrator in-process; it does not
accept shell commands, a configuration path, or arbitrary parameters. The
default configuration file is used. There is no API report-file output.
Dashboard mode serves only the packaged index and supported static asset
types. URL path segments are decoded and validated before lookup through
`importlib.resources`; traversal paths and directory listings are rejected.

The request body is limited to 4096 bytes. Active connections are capped at 32,
and each connection has a five-second socket timeout for stalled request lines,
headers, or bodies. Excess connections are closed without starting handler
threads. Malformed JSON, unexpected request
fields, non-loopback `Host` values, and untrusted browser `Origin` values are
rejected. The two exact Vite development origins remain allowed; dashboard
mode also accepts only an Origin that exactly matches the validated loopback
Host and configured port. No wildcard CORS headers are sent. Vite binds to
`127.0.0.1:5173` and proxies API requests to `127.0.0.1` at the configured API
port. Do not expose or tunnel either local server to an untrusted network.

Only one audit runs at a time; a concurrent audit request receives `409`.
Unexpected exceptions are logged with their type only and return a generic
error message, not exception details. The API returns the shared versioned
JSON report, including the recursive sensitive-value redaction and endpoint
privacy of the CLI report. The frontend performs runtime schema checks and
renders only returned checks; it does not generate diagnostic values or infer
compatibility, security, or readiness. Health polling and audits remain on
the local Vite-to-loopback path. No analytics, external network requests, or
data uploads are used.

For dashboard and development startup commands, see the root
[README](../README.md) and [development guide](../DEVELOPMENT.md).

## Exit and status semantics

The CLI returns 0 when it emits a report without `FAIL` results, 1 when a
diagnostic fails or JSON serialization cannot complete, and 2 for invalid
arguments or output-file errors. `PASS` means only that the individual check
completed as described; `WARNING` and `UNSUPPORTED` are preserved as distinct
statuses. Overall readiness remains `NOT_ASSESSED`.

## Implementation requirements

- Collect and display only data necessary for a documented check.
- Do not transmit host information unless a separately reviewed, explicit
  feature requires it.
- Never log secrets or include credentials in diagnostic results.
- Treat configuration and command output as potentially sensitive.
- Make any proposed remediation informational; do not modify system settings
  without a separately designed and explicitly authorized workflow.
- Document data sources, permissions, and limitations for each future check.

These are project design guardrails, not a claim that the eventual tool is
security-certified.
