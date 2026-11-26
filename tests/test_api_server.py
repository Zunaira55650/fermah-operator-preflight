import http.client
import json
import socket
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from fermah_preflight.api_server import create_server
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
        self.server = create_server(0, audit_function=self.audit)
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

    def test_health_is_loopback_only_and_does_not_enable_cors(self) -> None:
        status, headers, body = self.request("GET", "/api/health")

        self.assertEqual(self.server.server_address[0], "127.0.0.1")
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body), {"status": "ok"})
        self.assertEqual(headers["Cache-Control"], "no-store")
        self.assertEqual(headers["X-Content-Type-Options"], "nosniff")
        self.assertIsNone(headers.get("Access-Control-Allow-Origin"))
        self.audit.assert_not_called()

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
