"""Loopback-only HTTP API for the local operator diagnostics dashboard."""

import json
import logging
import socket
import threading
from collections.abc import Callable
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import cast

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

AuditFunction = Callable[
    [],
    tuple[tuple[DiagnosticResult, ...], AuditSections],
]
_LOGGER = logging.getLogger(__name__)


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


def _request_handler(audit_function: AuditFunction) -> type[BaseHTTPRequestHandler]:
    class ApiRequestHandler(BaseHTTPRequestHandler):
        server_version = "FermahPreflight"
        sys_version = ""

        def setup(self) -> None:
            self.request.settimeout(REQUEST_TIMEOUT_SECONDS)
            super().setup()

        def _local_server(self) -> LocalApiServer:
            return cast(LocalApiServer, self.server)

        def _send_bytes(self, status_code: int, body: bytes) -> None:
            self.send_response(status_code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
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
            if (
                host is None
                or host.casefold() not in allowed_hosts
                or len(origins) > 1
                or (
                    origins
                    and origins[0] not in ALLOWED_BROWSER_ORIGINS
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
            if self.path != "/api/health":
                self._reject(404, "not_found", "The requested API route was not found.")
                return
            self._send_json(200, {"status": "ok"})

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
) -> LocalApiServer:
    """Create the API server on IPv4 loopback; port zero is reserved for tests."""
    if isinstance(port, bool) or not isinstance(port, int) or not 0 <= port <= 65535:
        raise ValueError("port must be an integer between 0 and 65535")
    return LocalApiServer(
        (API_HOST, port),
        _request_handler(audit_function),
    )


def serve_api(port: int = DEFAULT_API_PORT) -> None:
    """Serve the dashboard API on 127.0.0.1 until interrupted."""
    with create_server(port) as server:
        print(f"Fermah Operator Preflight API listening on http://{API_HOST}:{server.server_port}")
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            print("\nStopping Fermah Operator Preflight API.")
