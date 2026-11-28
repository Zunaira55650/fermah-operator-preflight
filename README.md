# Fermah Operator Preflight

Fermah Operator Preflight is a local-first diagnostic tool and dashboard for
Prover Operators. It reports observed machine, configuration, telemetry, and
security checks. It does not claim compatibility or operator readiness.

The diagnostic engine reports host OS identity, CPU inventory, RAM, system
filesystem space, NVIDIA GPU/driver information, available CUDA versions, and
Docker/container tooling when installed. Telemetry inventory checks detect
OpenTelemetry Collector executables, Linux systemd service names, and Docker
containers whose image names positively identify a Collector. They do not
test telemetry connectivity or prove telemetry is functioning. It does not
contact Fermah services or claim undocumented operator requirements.
Linux/Ubuntu is the target for prover diagnostics; Windows inventory is
available for development, but Windows remains unsupported for complete
target diagnostics. Linux systemd checks are not attempted on Windows.

## Support and tested environments

- The Python package declares Python **3.10 or newer**. Python 3.10 uses the
  project's declared `tomli` compatibility dependency; newer Python versions
  use the standard-library TOML parser.
- The locked Vite toolchain requires Node.js satisfying
  `^20.19.0 || >=22.12.0` (20.19.0 or newer in 20.x, or 22.12.0 or newer).
  Use the `npm` version supplied with that Node.js installation.
- Linux/Ubuntu is the target for prover diagnostics, but no supported Ubuntu
  release or minimum Linux distribution version has been established.
- Windows is usable for development and partial inventory only. The project
  does not specify a minimum Windows release and does not provide complete
  target diagnostics there.
- Windows testing: the Python test suite and frontend lint/build were validated
  with Python 3.14.10, Node.js 26.13.0, and npm 11.20.0.
- Ubuntu 26.04.1 under WSL2: the Python test suite passed with Python 3.14.4
  (146 passed, 1 Windows-specific test skipped, no failures). This is WSL2
  testing only; native Linux testing is not yet complete, and this result does
  not establish native Ubuntu support or Fermah compatibility.
- Python 3.10 runtime testing has not yet been completed. These are test facts,
  not a broader compatibility certification.

The application runs locally and requires no paid hosting, Fermah account, or
Fermah API access. Installing dependencies may require internet access to
download packages from the Python and npm package registries; after
installation, the API and dashboard bind to loopback and do not send reports
to a remote service.

## Install on Ubuntu from a supplied wheel

This is the end-user workflow. Ask the project maintainer or your organization
for the built `.whl` file and place it in `~/Downloads`. This guide does not
assume a GitHub release or provide a download URL.

The installed wheel includes the dashboard files. **End users do not need
Node.js or npm**; those tools are needed only by maintainers when building the
frontend and release wheel.

These are generic Linux instructions, not a claim of native Ubuntu support.
The only Ubuntu test recorded here was Ubuntu 26.04.1 under WSL2; native Ubuntu
testing has not been completed. The project also does not verify official
Fermah compatibility or certify operator readiness.

### What you need

- Ubuntu and a terminal.
- Python 3.10 or newer, plus `venv` and `pip`.
- The wheel file supplied by your maintainer.
- Internet access may be needed during installation to fetch Python
  dependencies. Python 3.10 requires the `tomli` compatibility dependency;
  Python 3.11 and newer use the standard-library TOML parser.

On Ubuntu, install Python and the virtual-environment tools if they are not
already available:

```sh
sudo apt update
sudo apt install python3 python3-venv python3-pip
```

Check that the selected Python is 3.10 or newer:

```sh
python3 --version
```

### Install and start

Open a terminal and run the following. The wheel filename shown is for the
current project version; if your maintainer supplied a differently named
wheel, use its exact filename in the install command.

```sh
cd "$HOME/Downloads"
mkdir -p "$HOME/.venvs"
python3 -m venv "$HOME/.venvs/fermah-preflight"
source "$HOME/.venvs/fermah-preflight/bin/activate"
python -m pip install "./fermah_operator_preflight-0.1.0-py3-none-any.whl"
fermah-preflight dashboard
```

Keep the terminal open while the dashboard is running. Open
<http://127.0.0.1:8765> in your browser. To stop the dashboard, return to that
terminal and press **Ctrl+C**.

### Common installation problems

- **`venv` or `ensurepip` is unavailable:** install `python3-venv` and
  `python3-pip` with the Ubuntu commands above, then recreate the environment.
- **The wheel file cannot be found:** check that it is in `~/Downloads` and
  that the install command uses its exact filename.
- **Python is older than 3.10:** select or install Python 3.10 or newer, then
  create the virtual environment with that interpreter.
- **`fermah-preflight: command not found`:** activate the environment again
  with `source "$HOME/.venvs/fermah-preflight/bin/activate"` and confirm the
  installation completed.
- **The dashboard reports missing packaged frontend assets:** the supplied
  wheel was built without its frontend. Ask the maintainer for a correctly
  built wheel; end users do not need to install Node.js or build the frontend.
- **Port 8765 is already in use:** start with
  `fermah-preflight dashboard --port 8877` and open
  <http://127.0.0.1:8877> instead.

## Maintainer: build and verify a release wheel

Run this workflow from the repository root. It builds the frontend into the
Python package before producing the wheel. The maintainer needs Python 3.10 or
newer, `pip`, Node.js satisfying `^20.19.0 || >=22.12.0`, and the `npm`
version supplied with that Node.js installation. Building may require
internet access to download frontend and Python build dependencies.

```sh
cd frontend
npm ci
npm run build
cd ..
python3 -m pip wheel --no-deps --wheel-dir dist .
```

Verify that the wheel contains the dashboard entry page, the neutral favicon,
and generated JavaScript and CSS assets before distributing it:

```sh
python3 - <<'PY'
from pathlib import Path
from zipfile import ZipFile

wheels = list(Path("dist").glob("fermah_operator_preflight-*.whl"))
if len(wheels) != 1:
    raise SystemExit(f"Expected one project wheel in dist/, found {len(wheels)}")

wheel = wheels[0]
with ZipFile(wheel) as archive:
    contents = set(archive.namelist())

required = {
    "fermah_preflight/web/index.html",
    "fermah_preflight/web/preflight.svg",
}
missing = required - contents
web_assets = [
    name for name in contents
    if name.startswith("fermah_preflight/web/assets/")
]
if missing or not any(name.endswith(".js") for name in web_assets) or not any(
    name.endswith(".css") for name in web_assets
):
    raise SystemExit(
        f"Wheel is missing dashboard files: {sorted(missing)}; "
        f"web assets found: {sorted(web_assets)}"
    )

print(f"Verified dashboard files in {wheel}:")
for name in sorted(required | set(web_assets)):
    if name in contents:
        print(f"  {name}")
PY
```

Distribute only the verified wheel. End users should follow the Ubuntu
installation steps above; they do not need Node.js or npm.

## Prerequisites for source/development installs

- A copy of this project and a terminal opened at the project root (the folder
  containing `pyproject.toml`).
- Python 3.10 or newer with `venv` and `pip`.
- For frontend development or release builds, Node.js satisfying
  `^20.19.0 || >=22.12.0`, with `npm`. Users running a built Python package do
  not need Node.js or npm.
- Windows users need PowerShell. Linux users need a POSIX-compatible shell.
- NVIDIA, CUDA, Docker, OpenTelemetry Collector, and systemd tools are
  optional inventory sources; they are not required to install or run the
  application.

The Linux diagnostic target and Windows development limitations above are
intentional. The project does not yet verify readiness against authoritative
Fermah hardware, software, or configuration requirements.

## Install from source for development

Run these commands from the project root. Confirm that the reported Python
version is 3.10 or newer before creating the virtual environment.

### Windows PowerShell

```powershell
python --version
node --version
npm --version
python -m venv .venv
& .\.venv\Scripts\python.exe -m pip install -e .
Push-Location .\frontend
npm ci
Pop-Location
```

If `python` is not the intended interpreter and the Python launcher is
installed, replace the venv command with `py -3.10 -m venv .venv` (or select
another installed Python 3.10-or-newer version). The remaining commands use
the interpreter inside that environment and do not require changing
PowerShell execution policy.

### Linux

```sh
python3 --version
node --version
npm --version
python3 -m venv .venv
./.venv/bin/python -m pip install -e .
cd frontend
npm ci
cd ..
```

If `python3 -m venv` reports that `venv` or `ensurepip` is unavailable, install
the venv component provided for that Python by your Linux distribution, then
repeat the setup. `npm ci` installs the exact frontend dependencies recorded
in `frontend/package-lock.json`; do not replace it with an unpinned install.

Build the packageable frontend from `frontend/` with `npm run build`. This
places the generated static assets in the Python package; run this before
building a wheel. Node.js and npm are build-time dependencies only.

## Start the packaged dashboard

After installing a package built with the frontend assets, run:

```sh
fermah-preflight dashboard
```

The command starts the API and packaged dashboard together on
`http://127.0.0.1:8765/`. Use `--port 8877` to select another port. It reports
an error if the packaged frontend is missing or the port is occupied. The
server remains loopback-only.

## Run the dashboard in development mode

Use two terminals at the project root. The API listens on `127.0.0.1:8765` by
default; Vite serves the dashboard at `127.0.0.1:5173` and proxies `/api` to
the API. Start the API first.

### Terminal 1: Python API

Windows PowerShell:

```powershell
& .\.venv\Scripts\python.exe -m fermah_preflight serve --port 8765
```

Linux:

```sh
./.venv/bin/python -m fermah_preflight serve --port 8765
```

Leave this terminal running. It prints a listening message when ready. The
health endpoint is `http://127.0.0.1:8765/api/health`.

### Terminal 2: React dashboard

Windows PowerShell:

```powershell
Set-Location .\frontend
$env:FERMAH_PREFLIGHT_API_PORT = "8765"
npm run dev -- --host 127.0.0.1
```

Linux:

```sh
cd frontend
FERMAH_PREFLIGHT_API_PORT=8765 npm run dev -- --host 127.0.0.1
```

Open `http://127.0.0.1:5173` in a browser. The dashboard should show API
connectivity; select **Start an audit** to run checks. It uses only the
default configuration path and does not provide a way to select another file.
If you change the API port, pass the same port to `serve --port` and set
`FERMAH_PREFLIGHT_API_PORT` to that value. Keep Vite on port 5173: the API
accepts browser requests only from the documented local origins, and Vite is
configured to use that port strictly.

## Run diagnostics without the dashboard

Use the virtual-environment Python executable from the project root.

Windows PowerShell:

```powershell
& .\.venv\Scripts\python.exe -m fermah_preflight scan
& .\.venv\Scripts\python.exe -m fermah_preflight config-check
& .\.venv\Scripts\python.exe -m fermah_preflight security-check
& .\.venv\Scripts\python.exe -m fermah_preflight audit
& .\.venv\Scripts\python.exe -m fermah_preflight audit --config .\config.toml
```

Linux:

```sh
./.venv/bin/python -m fermah_preflight scan
./.venv/bin/python -m fermah_preflight config-check
./.venv/bin/python -m fermah_preflight security-check
./.venv/bin/python -m fermah_preflight audit
./.venv/bin/python -m fermah_preflight audit --config ./config.toml
```

`scan` reports available host inventory. `config-check` and `security-check`
accept an optional configuration path; otherwise they use
`~/.fermah/config/prover-node-config.toml` (`%USERPROFILE%\.fermah\config\...`
on Windows). `audit` combines system, configuration, and security results.
Configuration audits read regular files up to 1 MiB; symbolic links and
special files are not followed or read. A missing default configuration is
reported as a diagnostic and does not prevent `scan`.

## Export and interpret reports

Report-producing commands print text by default. Use `--format json` to print
JSON, or `--output` to create a JSON or text report file. For example:

```powershell
& .\.venv\Scripts\python.exe -m fermah_preflight audit --format json --output .\audit-report.json
```

```sh
./.venv/bin/python -m fermah_preflight audit --format json --output ./audit-report.json
```

Choose a new output path: the CLI refuses to overwrite an existing file.
Dashboard reports can be downloaded as JSON from the page. Reports may contain
observed host inventory, so keep exported files local and handle them as local
diagnostic data.

Statuses are `PASS`, `WARNING`, `FAIL`, and `UNSUPPORTED`. A warning may mean
information was unavailable or a caution was detected; read its explanation
and evidence. `PASS` applies only to that check. Every report marks overall
readiness `NOT_ASSESSED`: no official Fermah requirements have been verified
against the observed values, so the tool does not certify operator readiness
or compatibility. The CLI exits with 0 when a report has no `FAIL` checks, 1
when it contains a `FAIL` or cannot serialize, and 2 for invalid arguments or
report-file errors.

## Troubleshooting

- **`No module named fermah_preflight`:** run the command from the project
  root with the virtual-environment Python shown above, and confirm
  `python -m pip install -e .` completed there.
- **TOML parsing is unsupported on Python 3.10:** install the project into
  that same virtual environment with `pip install -e .`; this installs the
  declared `tomli` dependency for Python versions below 3.11.
- **`npm ci` reports an unsupported Node version:** use a version satisfying
  `^20.19.0 || >=22.12.0`, then rerun `npm ci` in `frontend/`.
- **Dashboard says the API is disconnected:** keep the API terminal running,
  check its listening message and open `http://127.0.0.1:8765/api/health`.
  Ensure `FERMAH_PREFLIGHT_API_PORT` matches the API's `--port`.
- **API/dashboard port 8765 is already in use:** choose another port for
  `serve --port` or `dashboard --port`. In development, also set the same
  `FERMAH_PREFLIGHT_API_PORT` in the frontend terminal.
- **Vite cannot start on port 5173:** free that port before starting Vite.
  The API's browser-origin allowlist and Vite configuration use port 5173.
- **Configuration is reported missing or unavailable:** this does not block
  host inventory. Pass an existing TOML path to the CLI; the dashboard uses
  only the default path.

## Stop the services

Press **Ctrl+C** in the dashboard terminal, then press **Ctrl+C** in the API
terminal. The API handles the interrupt and prints a stopping message. No
separate cleanup command is required.

## Architecture

- **Python diagnostic engine:** reusable, independently testable checks and
  structured results, independent of any UI.
- **Python CLI:** a thin user-facing entry point over the diagnostic engine.
  The `scan` command runs available host inventory checks. Report-producing
  commands support text (default) and versioned JSON; reports are written only
  when an output path is explicitly supplied. The separate `serve` command
  starts the local dashboard API. NVIDIA and Docker tooling are optional;
  missing or failing utilities are reported as unavailable rather than proof
  that hardware or a daemon is absent.
  Measured values are not compared to requirements and do not establish
  operator readiness.
- **Configuration audit:** `config-check [path]` reads and validates a local
  Prover Node TOML file separately from `scan`. With no path, it checks
  `~/.fermah/config/prover-node-config.toml`. It never writes the file,
  displays configuration values, contacts Fermah, or executes configured
  commands. Unknown fields and optional fields are not rejected.
- **Local security audit:** `security-check [path]` reports only sensitive
  value presence/empty summaries and selected configuration-file metadata.
  Linux POSIX permission bits and numeric owner/group IDs are inspected without
  reading secret-file contents. Windows ACL assessment is unsupported.
- **Unified audit:** `audit [--config path]` runs system inventory,
  configuration, and local security diagnostics in-process and reports each
  section separately. A missing configuration is reported without suppressing
  system inventory. Local endpoint details, configuration values, and
  secrets are not included.
- **Local API:** the Python standard-library server exposes health and unified
  audit endpoints on loopback only. The React/TypeScript dashboard proxies
  same-origin `/api` requests to it and renders returned, validated reports.
- **Documentation and tests:** documented requirements and security
  assumptions are kept separate from observed facts; checks have focused
  tests and must not report fabricated hardware or configuration data.

## Development

The Python package uses a `src/` layout. Python 3.11+ uses the standard-library
TOML parser; Python 3.10 uses the conditional `tomli` compatibility dependency.
After installation, run the tests from the project root:

```powershell
& .\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

The same command on Linux is:

```sh
./.venv/bin/python -m unittest discover -s tests -v
```

To view CLI help or scan the current environment:

```powershell
& .\.venv\Scripts\python.exe -m fermah_preflight --help
& .\.venv\Scripts\python.exe -m fermah_preflight scan
```

The corresponding Linux commands are:

```sh
./.venv/bin/python -m fermah_preflight --help
./.venv/bin/python -m fermah_preflight scan
```

Run frontend validation from `frontend/`:

```powershell
npm run lint
npm run build
```

See [DEVELOPMENT.md](DEVELOPMENT.md) for project status and the `docs/`
directory for requirements, architecture, and security notes.

## License

Fermah Operator Preflight is proprietary software. Free personal use
and internal business use are permitted under the terms in the LICENSE file.
Read LICENSE in the repository root before using the software.

Third-party components retain their original licenses. React, React DOM
and Scheduler are MIT-licensed. Their notices are provided in
src/fermah_preflight/THIRD_PARTY_NOTICES.txt.
