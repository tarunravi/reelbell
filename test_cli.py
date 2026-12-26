"""Exercise both transports against a disposable local HTTP fixture."""
import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

import cuehouse_cli as cli

SCRIPT = Path(__file__).with_name("cuehouse_cli.py")
ID = "d" * 32
TOKEN = "fixture-session-secret"
PRIVATE = "fixture-media-secret"
REQUEST = dict(id=ID, title="North Light", kind="episode", state="waiting", season=1, episode=3,
               message="Waiting for a safe match", path=PRIVATE)


class Fixture(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def reply(self, value, status=200):
        body = json.dumps(value).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        self.server.calls.append((self.path, None))
        if self.path == "/api/home":
            self.reply(dict(token=TOKEN, requests=[
                dict(REQUEST, parent="b" * 32),
                dict(id="b" * 32, kind="series", title="North Light", state="waiting", nextCheck=1234)
            ], scanned=1234,
                            library=[dict(id=ID, title="North Light", path=PRIVATE, episode="S01E01")],
                            sources=[dict(id=ID, name="North", enabled=True, kind="rss", url=PRIVATE)],
                            feeds={ID: dict(error="https://example.invalid/?token=" + PRIVATE,
                                            failures=1, count=2, rows=[PRIVATE])},
                            follows={ID: dict(title="North Light", season=1, after=2)}, saved={}))
        elif self.path == "/api/queue":
            self.reply(dict(state="Connected", rows=[dict(title="North Light", speed=40,
                                                          progress=.6, hash=PRIVATE, save_path=PRIVATE)]))
        else:
            self.reply({}, 404)

    def do_POST(self):
        expected = f"http://127.0.0.1:{self.server.server_port}"
        if self.headers.get("X-Cuehouse") != TOKEN or self.headers.get("Origin") != expected:
            self.reply({}, 403)
            return
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.server.calls.append((self.path, body))
        if self.path == "/api/search":
            self.reply([dict(id=ID, title="North Light S01E03", checkable=True, route=PRIVATE),
                        dict(id="f" * 32, title="North Light S01E04", checkable=False,
                             reason="No supported metadata")])
        elif self.path == "/api/request":
            self.reply(REQUEST)
        elif self.path == "/api/retry_request":
            self.reply(dict(error="Already active", details=PRIVATE, token=TOKEN), 409)
        elif self.path == "/api/cancel_request":
            self.reply(dict(REQUEST, state="cancelled", message="Cancelled " + TOKEN))
        elif self.path in ("/api/scan", "/api/retry", "/api/follow", "/api/unfollow"):
            self.reply(dict(ok=True, secret=PRIVATE, token=TOKEN))
        else:
            self.reply({}, 404)


class TestAgents(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), Fixture)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self):
        self.server.calls = []
        self.env = dict(os.environ, CUEHOUSE_PORT=str(self.server.server_port), CUEHOUSE_READ_ONLY="0")

    def invoke(self, *args, lines=None, code=0):
        data = "".join(json.dumps(line) + "\n" for line in (lines or []))
        process = subprocess.run([sys.executable, "-B", str(SCRIPT), *args], input=data,
                                 text=True, capture_output=True, timeout=10, env=self.env)
        self.assertNotIn(PRIVATE, process.stdout + process.stderr)
        self.assertNotIn(TOKEN, process.stdout + process.stderr)
        self.assertEqual(process.returncode, code, process.stderr)
        self.assertEqual(process.stderr, "")
        return [json.loads(line) for line in process.stdout.splitlines()]

    def test_episode_and_series(self):
        result, = self.invoke("request", "North Light", "--kind", "episode", "--season", "1",
                              "--episode", "3", "--quality", "720p")
        self.assertEqual(result["request"]["state"], "waiting")
        self.assertEqual(self.server.calls, [("/api/home", None), ("/api/request",
                           dict(title="North Light", kind="episode", season=1, episode=3, quality="720p"))])
        self.invoke("request", "North Light", "--kind", "series", "--season", "2")
        self.assertEqual(self.server.calls[-1], ("/api/request", dict(title="North Light", kind="series", season=2)))

    def test_search_never_selects_a_release(self):
        results, = self.invoke("search", "North Light", "--offset", "1")
        self.assertEqual(results["total"], 2)
        self.assertFalse(results["rows"][0]["checkable"])
        self.assertEqual(self.server.calls, [("/api/home", None), ("/api/search", {"query": "North Light"})])
        self.invoke("request-release", ID)
        self.assertEqual(self.server.calls[-1], ("/api/request", dict(offerId=ID)))

    def test_bad_input_never_reaches_service(self):
        for args in (("request", "North Light", "--kind", "episode", "--season", "2"),
                     ("request", "North Light", "--kind", "series", "--episode", "1"),
                     ("request", "North Light", "--episode", "1"), ("retry", "not-an-id"),
                     ("library", "--limit", "-1")):
            self.assertFalse(self.invoke(*args, code=1)[0]["ok"])
        self.assertEqual(self.server.calls, [])
        with patch.object(cli, "fetch") as mock:
            self.assertFalse(cli.execute("request", dict(title="North Light", kind="episode", season=True,
                                                         episode=1))["ok"])
            mock.assert_not_called()

    def test_reads_are_filtered(self):
        self.assertEqual(self.invoke("queue")[0]["rows"][0]["progress"], .6)
        self.assertEqual(self.invoke("sources")[0]["rows"][0]["failures"], 1)
        self.assertEqual(self.invoke("library", "north")[0]["total"], 1)
        self.assertEqual(self.invoke("library")[0]["total"], 1)
        self.assertEqual(self.invoke("follows")[0]["rows"][0]["id"], ID)
        self.assertEqual(self.invoke("status")[0]["rows"][0]["state"], "waiting")
        self.assertEqual(self.invoke("status", ID)[0]["request"]["title"], "North Light")
        series = self.invoke("status", "b" * 32)[0]
        self.assertEqual(series["request"]["nextCheck"], 1234)
        self.assertEqual(series["episodes"]["rows"][0]["id"], ID)
        self.assertFalse(self.invoke("status", "e" * 32, code=1)[0]["ok"])

    def test_write_results_and_errors(self):
        retry, = self.invoke("retry", ID, code=1)
        self.assertEqual(retry, dict(error="Already active", ok=False))
        self.assertEqual(self.invoke("cancel", ID)[0]["request"]["state"], "cancelled")
        for args in (("scan",), ("retry-source", ID), ("follow", "North Light", "--season", "1", "--after", "2"),
                     ("unfollow", ID)):
            self.assertEqual(self.invoke(*args), [dict(ok=True)])

    def test_no_automatic_retry_on_lost_response(self):
        with patch.object(cli, "fetch", side_effect=[{"token": TOKEN}, TimeoutError()]) as mock:
            result = cli.execute("request", {"title": "North Light"})
            self.assertFalse(result["ok"])
            self.assertIn("unknown", result["error"])
            self.assertEqual(mock.call_count, 2)

    def test_mcp_stdio(self):
        messages = [
            dict(id=1, method="initialize", params=dict(protocolVersion="2025-06-18")),
            dict(method="notifications/initialized"), dict(id=2, method="tools/list"),
            dict(id=3, method="tools/call", params=dict(name="cuehouse_request",
                 arguments={"kind": "movie", "title": "North Light", "year": 2021})),
            dict(id=4, method="tools/call", params=dict(name="cuehouse_retry", arguments={"id": ID})),
            dict(id=5, method="tools/call", params=dict(name="cuehouse_request", arguments={"extra": False})),
            dict(id=6, method="ping"),
        ]
        rows = self.invoke("mcp", lines=[dict(m, jsonrpc="2.0") for m in messages])
        self.assertEqual([r["id"] for r in rows], list(range(1, 7)))
        self.assertEqual(rows[0]["result"]["protocolVersion"], "2025-06-18")
        names = {tool["name"] for tool in rows[1]["result"]["tools"]}
        self.assertEqual(names, {"cuehouse_" + name for name in cli.COMMANDS})
        self.assertEqual(json.loads(rows[2]["result"]["content"][0]["text"])["request"]["id"], ID)
        self.assertEqual(rows[2]["result"]["structuredContent"]["request"]["id"], ID)
        self.assertTrue(rows[3]["result"]["isError"])
        self.assertTrue(rows[4]["result"]["isError"])
        self.assertEqual(self.server.calls.count(("/api/request", dict(title="North Light", kind="movie", year=2021))), 1)

    def test_mcp_requires_initialization_and_negotiates_legacy_text(self):
        call = dict(jsonrpc="2.0", method="tools/call", params=dict(name="cuehouse_status"))
        rows = self.invoke("mcp", lines=[dict(call, id=1),
            dict(id=2, jsonrpc="2.0", method="initialize", params=dict(protocolVersion="2024-11-05")),
            dict(jsonrpc="2.0", method="notifications/initialized"), dict(call, id=3)])
        self.assertEqual(rows[0]["error"]["code"], -32002)
        self.assertNotIn("structuredContent", rows[2]["result"])
        self.assertEqual(self.server.calls, [("/api/home", None)])

    def test_cli_and_mcp_share_a_real_temporary_request_ledger(self):
        from cuehouse import Cuehouse
        from server import Server
        with tempfile.TemporaryDirectory() as root, patch.dict(os.environ, clear=True, DATA_DIR=root,
                MEDIA_ROOT=root, INCOMING_ROOT=root), patch("sources._read") as read:
            read.return_value = (b"<rss><channel><item><title>North Light S01E03</title>"
                                 b"<size>55555</size></item></channel></rss>")
            app = Cuehouse()
            with Server(("127.0.0.1", 0), app) as server, patch.object(app.q, "call") as client:
                self.env["CUEHOUSE_PORT"] = str(server.server_port)
                threading.Thread(target=server.serve_forever, daemon=True).start()
                try:
                    self.assertEqual(self.invoke("sources")[0]["rows"], [])
                    source = app.sources.add(dict(name="Fixture", url="https://example.invalid/rss",
                                                  apiKey=PRIVATE))
                    self.assertEqual(self.invoke("sources")[0]["rows"][0]["id"], source["id"])
                    self.assertEqual(self.invoke("search", "North Light")[0]["total"], 1)
                    args = ["request", "North Light", "--kind", "episode", "--season", "1", "--episode", "4"]
                    row = self.invoke(*args)[0]["request"]
                    self.assertEqual(row["state"], "checking")
                    app.requests.process(row["id"])
                    messages = [
                        dict(id=1, method="initialize", params=dict(protocolVersion="2025-11-25")),
                        dict(method="notifications/initialized"),
                        dict(id=2, method="tools/call", params=dict(name="cuehouse_status",
                             arguments={"id": row["id"]})),
                        dict(id=3, method="tools/call", params=dict(name="cuehouse_request",
                             arguments=dict(kind="episode", title="North Light", season=1, episode=4))),
                        dict(id=4, method="tools/call", params=dict(name="cuehouse_cancel",
                             arguments={"id": row["id"]})),
                    ]
                    results = self.invoke("mcp", lines=[dict(m, jsonrpc="2.0") for m in messages])
                    requests = [r["result"]["structuredContent"]["request"] for r in results[1:]]
                    self.assertEqual([r["state"] for r in requests], ["waiting", "waiting", "cancelled"])
                    self.assertEqual(self.invoke("status", row["id"])[0]["request"]["state"], "cancelled")
                    self.assertEqual(len(app.requests.rows()), 1)
                    client.assert_not_called()
                finally:
                    server.shutdown()
                    app.pool.shutdown()
                    app.store.db.close()

    def test_read_only(self):
        self.env["CUEHOUSE_READ_ONLY"] = "1"
        rows = self.invoke("mcp", lines=[
            dict(id=1, jsonrpc="2.0", method="initialize"),
            dict(id=2, jsonrpc="2.0", method="tools/list"),
            dict(id=3, jsonrpc="2.0", method="tools/call", params=dict(name="cuehouse_request",
                 arguments=dict(title="North Light")))])
        self.assertEqual({t["name"] for t in rows[1]["result"]["tools"]}, {"cuehouse_" + n for n in cli.READ})
        self.assertEqual(rows[2]["error"]["code"], -32602)
        self.assertFalse(self.invoke("request", "North Light", code=2)[0]["ok"])
        self.assertEqual(self.server.calls, [])


if __name__ == "__main__":
    unittest.main()
