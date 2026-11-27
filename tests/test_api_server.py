import contextlib
import http.client
import io
import json
import signal
import socket
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from fermah_preflight.api_server import (
    FrontendAssetsUnavailableError,
    create_server,
    serve_dashboard,
)
from fermah_preflight.audit import run_unified_audit
from fermah_preflight.diagnostics import DiagnosticResult, DiagnosticStatus


class LocalApiServerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.results = (
            DiagnosticResult(
                check_id="hardware.cpu_inventory",
                category="hardware",
                title="CPU inventory",
                status=DiagnosticStatus.PASS,
                explanation="An observed local fact.",
                evidence=("A synthetic test result.",),
            ),
            DiagnosticResult(
                check_id="config.file",
                category="configuration",
                title="Configuration file",
                status=DiagnosticStatus.WARNING,
                explanation="No configuration was supplied.",
                evidence=("No file was created.",),
            ),
            DiagnosticResult(
                check_id="security.file_permissions",
                category="security",
                title="File permissions",
                status=DiagnosticStatus.UNSUPPORTED,
                explanation="This platform is unsupported.",
                evidence=("No ACL was inspected.",),
            ),
        )
        self.sections = {
            "system_inventory": ("System inventory", (self.results[0],)),
            "configuration_audit": ("Configuration audit", (self.results[1],)),
            "security_audit": ("Security audit", (self.results[2],)),
        }
        self.audit = Mock(return_value=(self.results, self.sections))
        self.server = create_server(
            0,
            audit_function=self.audit,
            serve_frontend=True,
        )
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.port = self.server.server_port

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)

    def request(
        self,
        method: str,
        path: str,
        *,
        body: bytes | None = None,
        headers: dict[str, str] | None = None,
    ) -> tuple[int, http.client.HTTPMessage, bytes]:
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=3)
        connection.request(method, path, body=body, headers=headers or {})
        response = connection.getresponse()
        response_body = response.read()
        result = response.status, response.headers, response_body
        connection.close()
        return result

    def raw_request(self, request: bytes) -> tuple[int, bytes]:
        with socket.create_connection(
            ("127.0.0.1", self.port),
            timeout=3,
        ) as connection:
            connection.sendall(request)
            response = http.client.HTTPResponse(connection)
            response.begin()
            return response.status, response.read()

    def frontend_resources(self, files: dict[str, bytes]):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        package_root = Path(temporary.name)
        for relative_path, content in files.items():
            resource_path = package_root.joinpath(*relative_path.split("/"))
            resource_path.parent.mkdir(parents=True, exist_ok=True)
            resource_path.write_bytes(content)
        return patch(
            "fermah_preflight.api_server.resources.files",
            return_value=package_root,
        )

    def test_health_is_loopback_only_and_does_not_enable_cors(self) -> None:
        status, headers, body = self.request("GET", "/api/health")

        self.assertEqual(self.server.server_address[0], "127.0.0.1")
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body), {"status": "ok"})
        self.assertEqual(headers["Cache-Control"], "no-store")
        self.assertEqual(headers["X-Content-Type-Options"], "nosniff")
        self.assertIsNone(headers.get("Access-Control-Allow-Origin"))
        self.audit.assert_not_called()

    def test_create_server_defaults_to_api_only_mode(self) -> None:
        server = create_server(0, audit_function=self.audit)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            connection = http.client.HTTPConnection(
                "127.0.0.1",
                server.server_port,
                timeout=3,
            )
            try:
                connection.request("GET", "/")
                response = connection.getresponse()
                body = response.read()
            finally:
                connection.close()

            self.assertEqual(response.status, 404)
            self.assertEqual(json.loads(body)["error"], "not_found")

            connection = http.client.HTTPConnection(
                "127.0.0.1",
                server.server_port,
                timeout=3,
            )
            try:
                connection.request(
                    "POST",
                    "/api/audit",
                    body=b"{}",
                    headers={
                        "Content-Type": "application/json",
                        "Origin": f"http://127.0.0.1:{server.server_port}",
                    },
                )
                response = connection.getresponse()
                body = response.read()
            finally:
                connection.close()

            self.assertEqual(response.status, 403)
            self.assertEqual(json.loads(body)["error"], "forbidden_origin")
            self.audit.assert_not_called()
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=2)

    def test_production_same_origin_requests_and_vite_origins_are_allowed(self) -> None:
        for hostname in ("127.0.0.1", "localhost"):
            with self.subTest(hostname=hostname):
                self.audit.reset_mock()
                host = f"{hostname}:{self.port}"
                status, _, _ = self.request(
                    "POST",
                    "/api/audit",
                    body=b"{}",
                    headers={
                        "Host": host,
                        "Origin": f"http://{host}",
                        "Content-Type": "application/json",
                    },
                )

                self.assertEqual(status, 200)
                self.audit.assert_called_once_with()

        self.audit.reset_mock()
        status, _, _ = self.request(
            "POST",
            "/api/audit",
            body=b"{}",
            headers={
                "Content-Type": "application/json",
                "Origin": "http://localhost:5173",
            },
        )
        self.assertEqual(status, 200)
        self.audit.assert_called_once_with()

    def test_production_origin_must_match_the_request_host(self) -> None:
        status, _, body = self.request(
            "POST",
            "/api/audit",
            body=b"{}",
            headers={
                "Host": f"127.0.0.1:{self.port}",
                "Origin": f"http://localhost:{self.port}",
                "Content-Type": "application/json",
            },
        )

        self.assertEqual(status, 403)
        self.assertEqual(json.loads(body)["error"], "forbidden_origin")
        self.audit.assert_not_called()

    def test_frontend_root_and_packaged_asset_types_are_served(self) -> None:
        files = {
            "web/index.html": b"<html>dashboard</html>",
            "web/favicon.svg": b"<svg>favicon</svg>",
            "web/assets/app.css": b"body { color: red; }",
            "web/assets/app.js": b"console.log('dashboard');",
            "web/assets/icon.svg": b"<svg>icon</svg>",
        }
        with self.frontend_resources(files):
            root_status, root_headers, root_body = self.request("GET", "/")
            self.assertEqual(root_status, 200)
            self.assertEqual(root_headers.get_content_type(), "text/html")
            self.assertEqual(root_body, files["web/index.html"])
            self.assertEqual(root_headers["X-Content-Type-Options"], "nosniff")
            self.assertIsNone(root_headers.get("Access-Control-Allow-Origin"))

            for path, relative_path, content_type in (
                ("/favicon.svg", "web/favicon.svg", "image/svg+xml"),
                ("/assets/app.css", "web/assets/app.css", "text/css"),
                ("/assets/app.js", "web/assets/app.js", "text/javascript"),
                ("/assets/icon.svg", "web/assets/icon.svg", "image/svg+xml"),
            ):
                with self.subTest(path=path):
                    status, headers, body = self.request("GET", path)
                    self.assertEqual(status, 200)
                    self.assertEqual(headers.get_content_type(), content_type)
                    self.assertEqual(body, files[relative_path])

        self.audit.assert_not_called()

    def test_missing_frontend_assets_and_directories_are_not_listed(self) -> None:
        with self.frontend_resources(
            {
                "web/index.html": b"<html>dashboard</html>",
                "web/assets/config.json": b'{"private":true}',
            }
        ):
            for path in (
                "/assets/missing.js",
                "/assets/",
                "/assets/config.json",
            ):
                with self.subTest(path=path):
                    status, _, body = self.request("GET", path)
                    self.assertEqual(status, 404)
                    self.assertEqual(json.loads(body)["error"], "not_found")

        self.audit.assert_not_called()

    def test_static_paths_cannot_traverse_outside_packaged_resources(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            package_root = Path(directory)
            web_root = package_root / "web"
            (web_root / "assets").mkdir(parents=True)
            secret = b"outside-packaged-resource"
            (package_root / "secret.svg").write_bytes(secret)

            with patch(
                "fermah_preflight.api_server.resources.files",
                return_value=package_root,
            ):
                for path in (
                    "/../secret.svg",
                    "/%2e%2e/secret.svg",
                    "/assets/%2e%2e/secret.svg",
                    "/assets/%252e%252e/secret.svg",
                    "/assets%2f..%2fsecret.svg",
                    "/%5c..%5csecret.svg",
                    "//secret.svg",
                ):
                    with self.subTest(path=path):
                        status, body = self.raw_request(
                            (
                                f"GET {path} HTTP/1.1\r\n"
                                f"Host: 127.0.0.1:{self.port}\r\n"
                                "Connection: close\r\n"
                                "\r\n"
                            ).encode("ascii")
                        )
                        self.assertEqual(status, 404)
                        self.assertNotIn(secret, body)

        self.audit.assert_not_called()

    def test_untrusted_origin_cannot_read_frontend_resources(self) -> None:
        files = {"web/index.html": b"<html>dashboard</html>"}
        with self.frontend_resources(files):
            status, _, body = self.request(
                "GET",
                "/",
                headers={"Origin": "https://untrusted.example"},
            )

        self.assertEqual(status, 403)
        self.assertEqual(json.loads(body)["error"], "forbidden_origin")
        self.audit.assert_not_called()

    def test_dashboard_startup_requires_packaged_assets(self) -> None:
        with (
            patch(
                "fermah_preflight.api_server._frontend_assets_available",
                return_value=False,
            ),
            patch("fermah_preflight.api_server.create_server") as create_server_mock,
        ):
            with self.assertRaises(FrontendAssetsUnavailableError):
                serve_dashboard(0)

        create_server_mock.assert_not_called()

    def test_dashboard_sigterm_prints_url_and_closes_server(self) -> None:
        created_servers = []

        def create_test_server(*args, **kwargs):
            server = create_server(*args, **kwargs)
            created_servers.append(server)
            return server

        previous_handler = signal.getsignal(signal.SIGTERM)
        output = io.StringIO()
        with (
            patch(
                "fermah_preflight.api_server._frontend_assets_available",
                return_value=True,
            ),
            patch(
                "fermah_preflight.api_server.create_server",
                side_effect=create_test_server,
            ),
            patch(
                "fermah_preflight.api_server.LocalApiServer.serve_forever",
                side_effect=lambda: signal.raise_signal(signal.SIGTERM),
            ),
            contextlib.redirect_stdout(output),
        ):
            serve_dashboard(0)

        self.assertEqual(len(created_servers), 1)
        server = created_servers[0]
        self.assertEqual(server.fileno(), -1)
        self.assertIn(
            f"http://127.0.0.1:{server.server_port}/",
            output.getvalue(),
        )
        self.assertIs(signal.getsignal(signal.SIGTERM), previous_handler)

    def test_audit_returns_the_existing_versioned_report_schema(self) -> None:
        status, headers, body = self.request(
            "POST",
            "/api/audit",
            body=b"{}",
            headers={
                "Content-Type": "application/json",
                "Origin": "http://127.0.0.1:5173",
            },
        )

        report = json.loads(body)
        self.assertEqual(status, 200)
        self.assertEqual(headers.get_content_type(), "application/json")
        self.assertEqual(report["command"], "audit")
        self.assertEqual(report["schema_version"], "1.0")
        self.assertEqual(report["summary"]["readiness"]["status"], "NOT_ASSESSED")
        self.assertEqual(
            set(report["sections"]),
            {"system_inventory", "configuration_audit", "security_audit"},
        )
        self.audit.assert_called_once_with()

    def test_short_valid_json_body_is_rejected_without_running_audit(self) -> None:
        connection = http.client.HTTPConnection(
            "127.0.0.1",
            self.port,
            timeout=3,
        )
        try:
            connection.putrequest("POST", "/api/audit", skip_host=True)
            connection.putheader("Host", f"127.0.0.1:{self.port}")
            connection.putheader("Content-Type", "application/json")
            connection.putheader("Content-Length", "4")
            connection.endheaders()
            connection.send(b"{}")
            assert connection.sock is not None
            connection.sock.shutdown(socket.SHUT_WR)

            response = connection.getresponse()
            body = response.read()
        finally:
            connection.close()

        self.assertEqual(response.status, 400)
        self.assertEqual(
            json.loads(body),
            {
                "error": "incomplete_request_body",
                "message": "The request body is shorter than the declared Content-Length.",
            },
        )
        self.audit.assert_not_called()

    def test_malformed_and_unexpected_audit_requests_are_rejected(self) -> None:
        malformed_status, _, malformed_body = self.request(
            "POST",
            "/api/audit",
            body=b'{"audit":',
            headers={"Content-Type": "application/json"},
        )
        extra_field_status, _, extra_field_body = self.request(
            "POST",
            "/api/audit",
            body=b'{"command":"unexpected"}',
            headers={"Content-Type": "application/json"},
        )

        self.assertEqual(malformed_status, 400)
        self.assertEqual(json.loads(malformed_body)["error"], "malformed_json")
        self.assertEqual(extra_field_status, 400)
        self.assertEqual(json.loads(extra_field_body)["error"], "invalid_request")
        self.audit.assert_not_called()

    def test_unexpected_browser_origin_and_host_are_rejected(self) -> None:
        origin_status, _, origin_body = self.request(
            "POST",
            "/api/audit",
            body=b"{}",
            headers={
                "Content-Type": "application/json",
                "Origin": "https://untrusted.example",
            },
        )
        host_status, _, host_body = self.request(
            "GET",
            "/api/health",
            headers={"Host": f"untrusted.example:{self.port}"},
        )

        self.assertEqual(origin_status, 403)
        self.assertEqual(json.loads(origin_body)["error"], "forbidden_origin")
        self.assertEqual(host_status, 403)
        self.assertEqual(json.loads(host_body)["error"], "forbidden_origin")
        self.audit.assert_not_called()

    def test_duplicate_host_headers_are_rejected_without_running_audit(self) -> None:
        valid_host = f"127.0.0.1:{self.port}"
        invalid_host = f"attacker.invalid:{self.port}"

        for hosts in ((valid_host, invalid_host), (invalid_host, valid_host)):
            with self.subTest(hosts=hosts):
                status, body = self.raw_request(
                    (
                        f"POST /api/audit HTTP/1.1\r\n"
                        f"Host: {hosts[0]}\r\n"
                        f"Host: {hosts[1]}\r\n"
                        "Content-Type: application/json\r\n"
                        "Content-Length: 2\r\n"
                        "Connection: close\r\n"
                        "\r\n"
                        "{}"
                    ).encode("ascii")
                )

                self.assertEqual(status, 400)
                self.assertEqual(
                    json.loads(body),
                    {
                        "error": "invalid_request",
                        "message": "The request headers are invalid.",
                    },
                )
                self.audit.assert_not_called()

    def test_duplicate_origin_headers_are_rejected_without_running_audit(self) -> None:
        status, body = self.raw_request(
            (
                f"POST /api/audit HTTP/1.1\r\n"
                f"Host: 127.0.0.1:{self.port}\r\n"
                "Origin: http://127.0.0.1:5173\r\n"
                "Origin: https://untrusted.example\r\n"
                "Content-Type: application/json\r\n"
                "Content-Length: 2\r\n"
                "Connection: close\r\n"
                "\r\n"
                "{}"
            ).encode("ascii")
        )

        self.assertEqual(status, 403)
        self.assertEqual(json.loads(body)["error"], "forbidden_origin")
        self.audit.assert_not_called()

    def test_conflicting_content_length_headers_are_rejected_without_running_audit(
        self,
    ) -> None:
        status, body = self.raw_request(
            (
                f"POST /api/audit HTTP/1.1\r\n"
                f"Host: 127.0.0.1:{self.port}\r\n"
                "Content-Type: application/json\r\n"
                "Content-Length: 2\r\n"
                "Content-Length: 3\r\n"
                "Connection: close\r\n"
                "\r\n"
                "{}"
            ).encode("ascii")
        )

        self.assertEqual(status, 400)
        self.assertEqual(json.loads(body)["error"], "invalid_request")
        self.audit.assert_not_called()

    def test_server_errors_are_generic_and_do_not_leak_exception_details(self) -> None:
        secret_marker = "synthetic-api-exception-secret"
        self.audit.side_effect = RuntimeError(secret_marker)

        with self.assertLogs("fermah_preflight.api_server", level="ERROR") as logs:
            status, _, body = self.request(
                "POST",
                "/api/audit",
                body=b"{}",
                headers={"Content-Type": "application/json"},
            )

        self.assertEqual(status, 500)
        self.assertEqual(json.loads(body)["error"], "audit_failed")
        self.assertNotIn(secret_marker, body.decode("utf-8"))
        self.assertNotIn(secret_marker, " ".join(logs.output))

    def test_api_report_preserves_recursive_secret_redaction(self) -> None:
        markers = (
            "synthetic-api-password-marker",
            "synthetic-api-token-marker",
            "http://127.0.0.1:4317/synthetic-api-endpoint-marker",
        )
        with tempfile.TemporaryDirectory() as directory:
            config_path = Path(directory) / "fixture.toml"
            config_path.write_text(
                f"""
[keystore]
password = "{markers[0]}"

[extra.nested]
access_token = "{markers[1]}"

[telemetry.export.otlp]
endpoint = "{markers[2]}"
""",
                encoding="utf-8",
            )

            def audit_fixture():
                with patch(
                    "fermah_preflight.audit.run_system_inventory",
                    return_value=(),
                ):
                    return run_unified_audit(config_path)

            secure_server = create_server(0, audit_function=audit_fixture)
            secure_thread = threading.Thread(
                target=secure_server.serve_forever,
                daemon=True,
            )
            secure_thread.start()
            connection = http.client.HTTPConnection(
                "127.0.0.1",
                secure_server.server_port,
                timeout=3,
            )
            try:
                connection.request(
                    "POST",
                    "/api/audit",
                    body=b"{}",
                    headers={"Content-Type": "application/json"},
                )
                response = connection.getresponse()
                response_body = response.read().decode("utf-8")
            finally:
                connection.close()
                secure_server.shutdown()
                secure_server.server_close()
                secure_thread.join(timeout=2)

        self.assertEqual(response.status, 200)
        for marker in markers:
            self.assertNotIn(marker, response_body)

    def test_concurrent_scan_is_rejected_while_first_scan_runs(self) -> None:
        started = threading.Event()
        release = threading.Event()
        first_response: list[int] = []

        def blocking_audit():
            started.set()
            if not release.wait(timeout=3):
                raise TimeoutError("test scan did not receive its release signal")
            return self.results, self.sections

        concurrent_server = create_server(0, audit_function=blocking_audit)
        concurrent_thread = threading.Thread(
            target=concurrent_server.serve_forever,
            daemon=True,
        )
        concurrent_thread.start()

        def run_first_request() -> None:
            connection = http.client.HTTPConnection(
                "127.0.0.1",
                concurrent_server.server_port,
                timeout=4,
            )
            try:
                connection.request(
                    "POST",
                    "/api/audit",
                    body=b"{}",
                    headers={"Content-Type": "application/json"},
                )
                first_response.append(connection.getresponse().status)
            finally:
                connection.close()

        request_thread = threading.Thread(target=run_first_request)
        request_thread.start()
        try:
            self.assertTrue(started.wait(timeout=2))
            connection = http.client.HTTPConnection(
                "127.0.0.1",
                concurrent_server.server_port,
                timeout=3,
            )
            try:
                connection.request(
                    "POST",
                    "/api/audit",
                    body=b"{}",
                    headers={"Content-Type": "application/json"},
                )
                second_status = connection.getresponse().status
            finally:
                connection.close()
            self.assertEqual(second_status, 409)
        finally:
            release.set()
            request_thread.join(timeout=4)
            concurrent_server.shutdown()
            concurrent_server.server_close()
            concurrent_thread.join(timeout=2)

        self.assertEqual(first_response, [200])

    def test_incomplete_request_headers_close_after_socket_timeout(self) -> None:
        with patch("fermah_preflight.api_server.REQUEST_TIMEOUT_SECONDS", 0.2):
            server = create_server(0, audit_function=self.audit)
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            connection = socket.create_connection(
                ("127.0.0.1", server.server_port),
                timeout=2,
            )
            try:
                connection.settimeout(2)
                connection.sendall(
                    (
                        f"GET /api/health HTTP/1.1\r\n"
                        f"Host: 127.0.0.1:{server.server_port}\r\n"
                    ).encode("ascii")
                )
                self.assertEqual(connection.recv(1), b"")
            finally:
                connection.close()
                server.shutdown()
                server.server_close()
                thread.join(timeout=2)

        self.audit.assert_not_called()

    def test_incomplete_request_body_times_out_without_running_audit(self) -> None:
        with patch("fermah_preflight.api_server.REQUEST_TIMEOUT_SECONDS", 0.2):
            server = create_server(0, audit_function=self.audit)
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            connection = socket.create_connection(
                ("127.0.0.1", server.server_port),
                timeout=2,
            )
            try:
                connection.settimeout(2)
                connection.sendall(
                    (
                        f"POST /api/audit HTTP/1.1\r\n"
                        f"Host: 127.0.0.1:{server.server_port}\r\n"
                        "Content-Type: application/json\r\n"
                        "Content-Length: 2\r\n\r\n{"
                    ).encode("ascii")
                )
                self.assertEqual(connection.recv(1), b"")
            finally:
                connection.close()
                server.shutdown()
                server.server_close()
                thread.join(timeout=2)

        self.audit.assert_not_called()

    def test_active_connection_limit_closes_excess_connections(self) -> None:
        started = threading.Event()
        release = threading.Event()
        first_response: list[int] = []

        def blocking_audit():
            started.set()
            if not release.wait(timeout=3):
                raise TimeoutError("test scan did not receive its release signal")
            return self.results, self.sections

        with patch("fermah_preflight.api_server.MAX_ACTIVE_CONNECTIONS", 1):
            server = create_server(0, audit_function=blocking_audit)
            server_thread = threading.Thread(
                target=server.serve_forever,
                daemon=True,
            )
            server_thread.start()

            def run_first_request() -> None:
                connection = http.client.HTTPConnection(
                    "127.0.0.1",
                    server.server_port,
                    timeout=3,
                )
                try:
                    connection.request(
                        "POST",
                        "/api/audit",
                        body=b"{}",
                        headers={"Content-Type": "application/json"},
                    )
                    first_response.append(connection.getresponse().status)
                finally:
                    connection.close()

            request_thread = threading.Thread(target=run_first_request)
            request_thread.start()
            try:
                self.assertTrue(started.wait(timeout=2))
                excess = socket.create_connection(
                    ("127.0.0.1", server.server_port),
                    timeout=2,
                )
                try:
                    excess.settimeout(2)
                    excess.sendall(
                        (
                            f"GET /api/health HTTP/1.1\r\n"
                            f"Host: 127.0.0.1:{server.server_port}\r\n\r\n"
                        ).encode("ascii")
                    )
                    try:
                        response = excess.recv(1)
                    except (ConnectionAbortedError, ConnectionResetError):
                        response = b""
                    self.assertEqual(response, b"")
                finally:
                    excess.close()
            finally:
                release.set()
                request_thread.join(timeout=3)
                server.shutdown()
                server.server_close()
                server_thread.join(timeout=2)

        self.assertEqual(first_response, [200])


if __name__ == "__main__":
    unittest.main()
