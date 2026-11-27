# Fermah Operator Preflight — Frontend

The React and TypeScript frontend is a responsive dashboard for local operator
diagnostics. It reads the local API health state and displays the actual
versioned audit report returned by the Python diagnostic engine. Until a
successful report is received, diagnostic values remain unassessed.

## Run locally

Start the Python API from the repository root in another terminal:

```powershell
$env:PYTHONPATH = "src"
python -m fermah_preflight serve --port 8765
```

From this directory, start Vite:

```powershell
$env:FERMAH_PREFLIGHT_API_PORT = "8765"
npm run dev -- --host 127.0.0.1
```

Open the local URL printed by Vite. The Vite development server proxies
same-origin `/api` requests to `127.0.0.1` on the configured API port. Both
servers are local; diagnostic data is not uploaded. Validate the frontend
with:

```powershell
npm run build
npm run lint
```

For a packaged production dashboard, `npm run build` writes the static bundle
into the Python package resource directory. The installed Python application
serves those files with the API; end users do not need Node.js or npm.

To build the static sample-data demo separately, run:

```powershell
npm run build:demo
```

This writes the demo bundle to `frontend/dist`. It uses fixed synthetic data,
does not contact the Python API, and does not scan the computer viewing it.
The persistent demo banner and sample-only labels distinguish it from the
normal local dashboard.

The UI uses the dependencies already listed in `package.json`; icons are inline
SVGs and no component library is required.
