"""Loopback-only HTTP API for the local operator diagnostics dashboard."""

import json
import logging
import signal
import socket
import threading
from collections.abc import Callable
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib import resources
from types import FrameType
from typing import cast
from urllib.parse import unquote, urlsplit

from .audit import run_unified_audit
from .diagnostics.model import DiagnosticResult
from .report import AuditSections, format_json_report

API_HOST = "127.0.0.1"
DEFAULT_API_PORT = 8765
MAX_REQUEST_BYTES = 4096
MAX_ACTIVE_CONNECTIONS = 32
REQUEST_TIMEOUT_SECONDS = 5
ALLOWED_BROWSER_ORIGINS = frozenset(
    {
        "http://127.0.0.1:5173",
        "http://localhost:5173",
    }
)
_STATIC_CONTENT_TYPES = {
    ".css": "text/css; charset=utf-8",
    ".html": "text/html; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".svg": "image/svg+xml",
}

AuditFunction = Callable[
    [],
    tuple[tuple[DiagnosticResult, ...], AuditSections],
]
_LOGGER = logging.getLogger(__name__)


class FrontendAssetsUnavailableError(RuntimeError):
    """Raised when a dashboard launch has no complete packaged frontend."""


def _frontend_assets_available() -> bool:
    try:
        web_root = resources.files("fermah_preflight").joinpath("web")
        if not web_root.joinpath("index.html").is_file():
            return False
        assets = web_root.joinpath("assets")
        if not assets.is_dir():
            return False
        available_types = {
            asset.name.rsplit(".", 1)[-1]
            for asset in assets.iterdir()
            if asset.is_file()
        }
        return {"css", "js"}.issubset(available_types)
    except (FileNotFoundError, NotADirectoryError):
        return False


def _handle_sigterm(_signum: int, _frame: FrameType | None) -> None:
    raise KeyboardInterrupt


def _read_frontend_asset(request_target: str) -> tuple[bytes, str] | None:
    if not request_target.startswith("/") or request_target.startswith("//"):
        return None

    try:
        path = unquote(urlsplit(request_target).path, errors="strict")
    except (UnicodeDecodeError, ValueError):
        return None
    if (
        not path.startswith("/")
        or path.startswith("//")
        or "\\" in path
        or "\x00" in path
    ):
        return None

    if path == "/":
        segments = ("index.html",)
    else:
        segments = tuple(path[1:].split("/"))
    if any(
        not segment
        or segment in {".", ".."}
        or not segment.isascii()
        or not all(character.isalnum() or character in "._-" for character in segment)
        for segment in segments
    ):
        return None

    extension = "." + segments[-1].rsplit(".", 1)[-1].lower()
    if not (
        segments == ("index.html",)
        or (len(segments) == 1 and extension == ".svg")
        or (
            len(segments) == 2
            and segments[0] == "assets"
            and extension in {".css", ".js", ".svg"}
        )
    ):
        return None

    asset = resources.files("fermah_preflight").joinpath("web", *segments)
    try:
        if not asset.is_file():
            return None
        return asset.read_bytes(), _STATIC_CONTENT_TYPES[extension]
    except (FileNotFoundError, IsADirectoryError, NotADirectoryError):
        return None


class LocalApiServer(ThreadingHTTPServer):
    """Threaded local server with bounded connections and one active audit."""

    allow_reuse_address = True
    daemon_threads = True
    request_queue_size = MAX_ACTIVE_CONNECTIONS

    def __init__(
        self,
        server_address: tuple[str, int],
        request_handler: type[BaseHTTPRequestHandler],
    ) -> None:
        self.audit_lock = threading.Lock()
        self._connection_slots = threading.BoundedSemaphore(MAX_ACTIVE_CONNECTIONS)
        super().__init__(server_address, request_handler)

    def process_request(
        self,
        request: socket.socket,
        client_address: tuple[str, int],
    ) -> None:
        if not self._connection_slots.acquire(blocking=False):
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, client_address)
        except BaseException:
            self._connection_slots.release()
            raise

    def process_request_thread(
        self,
        request: socket.socket,
        client_address: tuple[str, int],
    ) -> None:
        try:
            super().process_request_thread(request, client_address)
        finally:
            self._connection_slots.release()


def _request_handler(
    audit_function: AuditFunction,
    *,
    serve_frontend: bool = False,
) -> type[BaseHTTPRequestHandler]:
    class ApiRequestHandler(BaseHTTPRequestHandler):
        server_version = "FermahPreflight"
        sys_version = ""

        def setup(self) -> None:
            self.request.settimeout(REQUEST_TIMEOUT_SECONDS)
            super().setup()

        def _local_server(self) -> LocalApiServer:
            return cast(LocalApiServer, self.server)

        def _send_bytes(
            self,
            status_code: int,
            body: bytes,
            content_type: str = "application/json; charset=utf-8",
        ) -> None:
            self.send_response(status_code)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.end_headers()
            try:
                self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError):
                return

        def _send_json(self, status_code: int, payload: object) -> None:
            body = json.dumps(
                payload,
                ensure_ascii=True,
                separators=(",", ":"),
                allow_nan=False,
            ).encode("utf-8")
            self._send_bytes(status_code, body)

        def _reject(self, status_code: int, code: str, message: str) -> None:
            self._send_json(
                status_code,
                {
                    "error": code,
                    "message": message,
                },
            )

        def _validate_local_request(self) -> bool:
            port = self._local_server().server_port
            allowed_hosts = {
                f"127.0.0.1:{port}".casefold(),
                f"localhost:{port}".casefold(),
            }
            hosts = self.headers.get_all("Host", [])
            if len(hosts) > 1:
                self._reject(
                    400,
                    "invalid_request",
                    "The request headers are invalid.",
                )
                return False
            host = hosts[0] if hosts else None
            origins = self.headers.get_all("Origin", [])
            same_origin = (
                serve_frontend
                and host is not None
                and bool(origins)
                and origins[0] == f"http://{host.casefold()}"
            )
            if (
                host is None
                or host.casefold() not in allowed_hosts
                or len(origins) > 1
                or (
                    origins
                    and origins[0] not in ALLOWED_BROWSER_ORIGINS
                    and not same_origin
                )
            ):
                self._reject(
                    403,
                    "forbidden_origin",
                    "This local API rejected the request origin or host.",
                )
                return False
            return True

        def do_GET(self) -> None:
            if not self._validate_local_request():
                return
            if self.path == "/api/health":
                self._send_json(200, {"status": "ok"})
                return
            if not serve_frontend:
                self._reject(404, "not_found", "The requested API route was not found.")
                return
            try:
                frontend_asset = _read_frontend_asset(self.path)
            except OSError as error:
                _LOGGER.error(
                    "Packaged frontend resource failed (%s)",
                    type(error).__name__,
                )
                self._reject(
                    500,
                    "frontend_unavailable",
                    "The requested frontend resource could not be served.",
                )
                return
            if frontend_asset is None:
                self._reject(404, "not_found", "The requested API route was not found.")
                return
            body, content_type = frontend_asset
            self._send_bytes(200, body, content_type)

        def do_POST(self) -> None:
            if not self._validate_local_request():
                return
            if self.path != "/api/audit":
                self._reject(404, "not_found", "The requested API route was not found.")
                return
            if self.headers.get("Transfer-Encoding") is not None:
                self._reject(400, "invalid_request", "Transfer-encoded request bodies are not accepted.")
                return
            if self.headers.get_content_type() != "application/json":
                self._reject(415, "unsupported_media_type", "Send an application/json request.")
                return

            lengths = self.headers.get_all("Content-Length", [])
            if not lengths:
                self._reject(411, "length_required", "A request Content-Length is required.")
                return
            if len(lengths) != 1:
                self._reject(400, "invalid_request", "The request Content-Length is invalid.")
                return
            try:
                content_length = int(lengths[0])
            except ValueError:
                self._reject(400, "invalid_request", "The request Content-Length is invalid.")
                return
            if content_length < 0:
                self._reject(400, "invalid_request", "The request Content-Length is invalid.")
                return
            if content_length > MAX_REQUEST_BYTES:
                self._reject(413, "request_too_large", "The request body exceeds the allowed size.")
                return

            try:
                request_body_bytes = self.rfile.read(content_length)
                if len(request_body_bytes) != content_length:
                    self.close_connection = True
                    self._reject(
                        400,
                        "incomplete_request_body",
                        "The request body is shorter than the declared Content-Length.",
                    )
                    return
                request_body = request_body_bytes.decode("utf-8")
                request_data = json.loads(request_body)
            except TimeoutError:
                self.close_connection = True
                return
            except (UnicodeDecodeError, json.JSONDecodeError):
                self._reject(400, "malformed_json", "The request body must be valid UTF-8 JSON.")
                return
            if not isinstance(request_data, dict) or request_data:
                self._reject(
                    400,
                    "invalid_request",
                    "The audit request must be an empty JSON object.",
                )
                return

            server = self._local_server()
            if not server.audit_lock.acquire(blocking=False):
                self._send_json(
                    409,
                    {
                        "error": "audit_in_progress",
                        "message": "A local audit is already running.",
                    },
                )
                return

            try:
                results, sections = audit_function()
                report = format_json_report("audit", results, sections=sections)
                response_body = report.encode("utf-8")
            except Exception as error:
                _LOGGER.error("Unified audit API failed (%s)", type(error).__name__)
                response_body = b""
            finally:
                server.audit_lock.release()

            if not response_body:
                self._reject(
                    500,
                    "audit_failed",
                    "The local audit could not be completed.",
                )
                return
            self._send_bytes(200, response_body)

        def do_OPTIONS(self) -> None:
            if not self._validate_local_request():
                return
            self._reject(405, "method_not_allowed", "This API route does not accept OPTIONS.")

        def log_message(self, format_string: str, *args: object) -> None:
            _LOGGER.debug("Local API request: %s", format_string % args)

    return ApiRequestHandler


def create_server(
    port: int = DEFAULT_API_PORT,
    *,
    audit_function: AuditFunction = run_unified_audit,
    serve_frontend: bool = False,
) -> LocalApiServer:
    """Create the API server on IPv4 loopback; port zero is reserved for tests."""
    if isinstance(port, bool) or not isinstance(port, int) or not 0 <= port <= 65535:
        raise ValueError("port must be an integer between 0 and 65535")
    return LocalApiServer(
        (API_HOST, port),
        _request_handler(audit_function, serve_frontend=serve_frontend),
    )


def serve_api(port: int = DEFAULT_API_PORT) -> None:
    """Serve the dashboard API on 127.0.0.1 until interrupted."""
    with create_server(port) as server:
        print(f"Fermah Operator Preflight API listening on http://{API_HOST}:{server.server_port}")
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            print("\nStopping Fermah Operator Preflight API.")


def serve_dashboard(port: int = DEFAULT_API_PORT) -> None:
    """Serve the packaged dashboard and API on 127.0.0.1 until interrupted."""
    if not _frontend_assets_available():
        raise FrontendAssetsUnavailableError(
            "The packaged frontend index, JavaScript, or CSS assets are missing."
        )
    if threading.current_thread() is not threading.main_thread():
        raise RuntimeError("The dashboard server must run in the main thread.")

    previous_sigterm_handler = signal.getsignal(signal.SIGTERM)
    signal.signal(signal.SIGTERM, _handle_sigterm)
    try:
        with create_server(port, serve_frontend=True) as server:
            print(
                "Fermah Operator Preflight dashboard listening at "
                f"http://{API_HOST}:{server.server_port}/"
            )
            try:
                server.serve_forever()
            except KeyboardInterrupt:
                print("\nStopping Fermah Operator Preflight dashboard.")
    finally:
        signal.signal(signal.SIGTERM, previous_sigterm_handler)
