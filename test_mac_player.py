"""Mac companion tests. Synthetic addresses, in-memory subprocesses and loopback only."""
import http.client
import io
import json
import os
from pathlib import Path
import socket
import tempfile
import threading
import unittest
from unittest.mock import Mock, patch

import mac_player as player


HOST = "video.invalid"
URL = f"https://{HOST}/watch/episode-show-123/ep-12"
ORIGIN = "http://cuehouse.localhost:19248"


class TestCompanion(unittest.TestCase):
    def setUp(self):
        server = player.ThreadingHTTPServer((player.LOOPBACK, 0), player.Handler)
        server.config = (HOST, "my-server")
        self.address = server.server_address
        threading.Thread(target=server.serve_forever, args=(.02,), daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        mock = patch.object(player, "launch", return_value=None)
        self.launch = mock.start()
        self.addCleanup(mock.stop)

    def request(self, method="POST", path="/watch", origin=ORIGIN, host="127.0.0.1:19249",
                mime="application/json", body=None):
        headers = {"Host": host, "Content-Type": mime, "Access-Control-Request-Method": "POST"}
        if origin:
            headers["Origin"] = origin
        conn = http.client.HTTPConnection(*self.address, timeout=2)
        self.addCleanup(conn.close)
        conn.request(method, path, json.dumps({"url": URL} if body is None else body), headers)
        response = conn.getresponse()
        raw = response.read()
        return response.status, response.headers.get("Access-Control-Allow-Origin"), json.loads(raw) if raw else None

    def test_cors_and_open(self):
        for origin in player.ORIGINS:
            self.assertEqual(self.request("OPTIONS", origin=origin), (204, origin, None))
        self.launch.assert_not_called()
        self.assertEqual(self.request(host="cuehouse.localhost:19249"), (200, ORIGIN, {"ok": True}))
        self.launch.assert_called_once_with(URL, HOST, "my-server")
        self.launch.return_value = "Reader unavailable"
        self.assertEqual(self.request(), (503, ORIGIN, {"error": "Reader unavailable"}))

    def test_cross_origin_and_bad_requests(self):
        self.assertEqual(self.request("OPTIONS", origin="https://outside.invalid")[:2], (403, None))
        for inputs in (dict(host="outside.invalid"), dict(origin=None), dict(origin=ORIGIN + ".invalid"),
                       dict(path="//watch"), dict(path="/watch?url=other"), dict(origin="null")):
            self.assertEqual(self.request(**inputs)[0], 403)
        self.assertEqual(self.request(mime="text/plain")[0], 415)
        for body in ({"url": URL, "extra": True}, ["url"], {"url": 42}, {"url": "x" * 1024}):
            self.assertEqual(self.request(body=body)[0], 400)
        self.launch.assert_not_called()

    def test_strict_episode_address(self):
        for address in (URL + "?x=1", URL + "#fragment", URL + "\n", URL.replace("https:", "http:"),
                        URL.replace(HOST, "a." + HOST), URL.replace(HOST, HOST + ":443"),
                        URL.replace(HOST, HOST + "@evil.invalid"), URL.replace(HOST, "videoXinvalid"),
                        URL.replace("/watch/", "/watch/../"), URL.replace("/ep-12", "/ep-0"),
                        URL.replace("/watch/", "/watch/%2F"), URL.replace("ep-12", "movie")):
            self.assertEqual(self.request(body={"url": address})[0], 400)
        self.launch.assert_not_called()


class TestIsolation(unittest.TestCase):
    def test_reject_bad_environment(self):
        for host, ssh in (("127.0.0.1", "box"), ("", "box"), (HOST, "-Fbad"), (HOST, "box;touch")):
            with patch.dict(os.environ, CUEHOUSE_WATCH_HOST=host, CUEHOUSE_SSH_HOST=ssh):
                with self.assertRaises(ValueError):
                    player.configuration()

    def test_launch_options_and_blocked_popups(self):
        with tempfile.TemporaryDirectory() as directory:
            args = player.browser_args(URL, 3456, directory)
            prefs = json.loads(Path(directory, "Default", "Preferences").read_text())
            self.assertIn("--proxy-server=http://127.0.0.1:3456", args)
            self.assertIn("--proxy-bypass-list=<-loopback>", args)
            self.assertIn("--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1", args)
            self.assertIn("--use-mock-keychain", args)
            self.assertIn("--password-store=basic", args)
            self.assertIn("--disable-quic", args)
            self.assertIn("--force-webrtc-ip-handling-policy=disable_non_proxied_udp", args)
            self.assertIn("--app=" + URL, args)
            for name in ("automatic_downloads", "popups"):
                self.assertEqual(prefs["profile"]["default_content_setting_values"][name], 2)
            ssh = player.tunnel_args("my-server", 3456)
            self.assertIn("127.0.0.1:3456:/run/cuehouse-browser/https.sock", ssh)
            for option in ("BatchMode=yes", "UseKeychain=no", "ForwardAgent=no", "StrictHostKeyChecking=yes"):
                self.assertIn("-o" + option, ssh)

    def test_private_runtime_directory(self):
        with patch.dict(os.environ, CUEHOUSE_WATCH_HOST=HOST, CUEHOUSE_SSH_HOST="box"):
            with patch.object(player,"PROXY","/run/user/1000/cuehouse-https.sock"):
                self.assertEqual(player.configuration(), (HOST,"box"))
            with patch.object(player,"PROXY","/tmp/other.sock"), self.assertRaises(ValueError):
                player.configuration()

    def test_probe_requires_working_connect(self):
        ssh = Mock()
        ssh.poll.return_value = None
        with patch("socket.create_connection") as connect:
            connection = connect.return_value
            for status in (b"", b"HTTP/1.1 403 Denied\r\n", b"HTTP/1.1 2000\r\n"):
                connection.makefile.return_value = io.BytesIO(status)
                with self.assertRaises(OSError):
                    player.probe(ssh, 3456, HOST)
            connection.makefile.return_value = io.BytesIO(b"HTTP/1.1 200 Connection established\r\n")
            player.probe(ssh, 3456, HOST)
            connect.assert_called_with(("127.0.0.1", 3456), timeout=1)
            connection.sendall.assert_called_with(b"CONNECT video.invalid:443 HTTP/1.1\r\nHost: video.invalid:443\r\n\r\n")

    def test_no_browser_if_probe_fails(self):
        with patch("subprocess.Popen") as popen, patch.object(player, "probe", side_effect=socket.timeout):
            popen.return_value.poll.return_value = None
            self.assertTrue(player.launch(URL, HOST, "my-server"))
            self.assertEqual(popen.call_count, 1)
            popen.return_value.terminate.assert_called_once()

    def test_window_closed_on_tunnel_exit(self):
        ssh, browser = Mock(), Mock()
        ssh.poll.side_effect = [None, 1, 1]
        browser.poll.return_value = None
        with patch("subprocess.Popen", side_effect=[ssh, browser]) as popen, patch.object(player, "probe"), \
                patch("threading.Thread") as run, patch("time.sleep"):
            self.assertIsNone(player.launch(URL, HOST, "my-server"))
            profile = next(a.split("=", 1)[1] for a in popen.call_args.args[0] if a.startswith("--user-data-dir="))
            self.assertTrue(Path(profile).is_dir())
            run.call_args.kwargs["target"]()
            browser.terminate.assert_called_once()
            self.assertFalse(Path(profile).exists())
