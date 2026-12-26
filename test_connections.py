import os
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from types import SimpleNamespace
from unittest.mock import Mock, patch

import connections
from services import Hold, Qbit


class ConnectionTests(unittest.TestCase):
    def setUp(self):
        env = patch.dict(os.environ, {"QBIT_TRUST_LOOPBACK": "1",
                                      "QBIT_URL": "http://127.0.0.1:8080"}, clear=True)
        env.start()
        self.addCleanup(env.stop)
        self.app = SimpleNamespace(q=Qbit(), sources=Mock(), streams=Mock(),
                                   store=Mock(), directory=Mock())
        self.app.sources.list.return_value = [
            dict(id="a", enabled=True, name="private"), dict(id="b", enabled=False)]
        self.app.store.all.return_value = {"a": {"error": "private", "rows": ["private"]}}
        self.app.streams.list.return_value = [
            dict(kind="index", error="private"), dict(kind="video", error="")]
        self.app.directory.status.return_value = dict(vpn=True, sites=["private"])

    def test_status_only_summaries(self):
        self.app.q.base = "https://[::1]/private"
        self.assertEqual(connections.action(self.app, "connection_status", {}), dict(
            endpoint="https://[::1]:443", vpn=True, feeds=dict(total=2, enabled=1, errors=1),
            indexes=dict(total=1, errors=1)))
        self.app.directory.status.assert_called_once_with()
        self.app.store.all.assert_called_once_with("snapshots")

    def test_invalid_or_missing_configuration(self):
        with patch("connections.Qbit") as client:
            for base in ("", "http://user:private@127.0.0.1", "http://127.0.0.1:99999",
                         "http://127.0.0.1?token=private", "http://example.org", "http://["):
                self.app.q.base = base
                self.assertFalse(connections.action(self.app, "connection_status", {})["endpoint"])
                with self.assertRaises(Hold):
                    connections.action(self.app, "connection_test", {})
            client.assert_not_called()

    def test_no_retarget(self):
        before = self.app.q.base
        with patch("connections.Qbit") as client:
            for route in ("connection_save", "connection_test", "connection_status"):
                with self.assertRaises(Hold):
                    connections.action(self.app, route, {"port": 8888})
            self.assertEqual(self.app.q.base, before)
            self.assertFalse(self.app.store.mock_calls)
            client.assert_not_called()

    def test_only_configured_version_path(self):
        calls = []

        class Fixture(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):
                calls.append((self.path, self.headers.get("Cookie"), self.headers.get("Authorization")))
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b"v5.3.0\n")

        with HTTPServer(("127.0.0.1", 0), Fixture) as server:
            os.environ["QBIT_URL"] = f"http://127.0.0.1:{server.server_port}/private"
            self.app.q = Qbit()
            thread = threading.Thread(target=server.serve_forever, args=(0.01,))
            thread.start()
            try:
                result = connections.action(self.app, "connection_test", {})
            finally:
                server.shutdown()
                thread.join()
            self.assertEqual(result, dict(endpoint=f"http://127.0.0.1:{server.server_port}",
                                          version="v5.3.0"))
            self.assertEqual(calls, [("/private/api/v2/app/version", None, None)])

    def test_configured_login_and_failures_are_private(self):
        os.environ["QBIT_TRUST_LOOPBACK"] = "0"
        with patch("connections.Qbit") as factory:
            client = factory.return_value
            client.base = self.app.q.base
            client.call.side_effect = [b"v5.3.1", b"v5.private", b"v4.6.2", OSError("private")]
            self.assertEqual(connections.action(self.app, "connection_test", {})["version"], "v5.3.1")
            client.login.assert_called_once_with()
            for _ in range(3):
                with self.assertRaises(Hold) as error:
                    connections.action(self.app, "connection_test", {})
                self.assertNotIn("private", str(error.exception))
            client.base = "http://127.0.0.1:9000"
            client.reset_mock()
            with self.assertRaises(Hold):
                connections.action(self.app, "connection_test", {})
            client.login.assert_not_called()
