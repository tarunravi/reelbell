"""Control and media path tests without any external connections."""
from contextlib import contextmanager
from email.message import Message
import io
import ipaddress
import json
import os
from pathlib import Path
import socket
import socketserver
import tempfile
import threading
import unittest
from unittest.mock import patch

from cuehouse import Store
import stream_client
import vpn_stream
from services import Hold


class Reader(socketserver.BaseRequestHandler):
    def handle(self):
        vpn_stream.serve(self.request)


class Sample(io.BytesIO):
    def __init__(self, status=206, mime="video/mp4", span="bytes 0-3/8"):
        super().__init__(b"test")
        self.status = status
        self.length = 4
        self.headers = Message()
        self.headers["Content-Type"] = mime
        self.headers["Content-Range"] = span
        self.getheader = self.headers.get


class TestVPN(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = str(Path(tmp.name, "stream.sock"))
        self.enter_patch(patch.dict(os.environ, CUEHOUSE_VPN_SOCKET=self.path))
        self.enter_patch(patch("socket.if_nametoindex", return_value=5))
        reader = socketserver.UnixStreamServer(self.path, Reader)
        threading.Thread(target=reader.serve_forever, args=(.02,), daemon=True).start()
        self.addCleanup(reader.server_close)
        self.addCleanup(reader.shutdown)

    def enter_patch(self, context):
        result = context.start()
        self.addCleanup(context.stop)
        return result

    def test_closed_without_socket_or_tunnel(self):
        with patch("vpn_stream.request") as outbound:
            for path in ("", self.path + "-missing", self.path):
                with patch.dict(os.environ, CUEHOUSE_VPN_SOCKET=path), \
                        patch("socket.if_nametoindex", side_effect=OSError):
                    with self.assertRaises(Hold):
                        stream_client.read_feed("https://public.invalid/feed", 8192)
                    with self.assertRaises(Hold):
                        with stream_client.channel("video", url="https://public.invalid/video.mp4"):
                            self.fail()
            outbound.assert_not_called()

    def test_https_is_interface_bound(self):
        with patch("socket.socket") as factory:
            sock = factory.return_value
            sock.setsockopt.side_effect = OSError
            with self.assertRaises(OSError):
                vpn_stream._connect(ipaddress.ip_address("1.1.1.1"), 4)
            sock.setsockopt.assert_called_once_with(socket.SOL_SOCKET, socket.SO_BINDTODEVICE, b"tun0\0")
            sock.connect.assert_not_called()
            sock.close.assert_called_once()

    def test_private_destinations_rejected(self):
        with patch("vpn_stream._connect") as connect, patch("socket.getaddrinfo") as dns:
            for url in ("https://127.0.0.1/x", "https://[::1]/x", "http://example.org/test"):
                with self.assertRaises(Hold):
                    stream_client.read_feed(url, 1024)
            connect.assert_not_called()
            dns.assert_not_called()
        with patch("vpn_stream._https") as https:
            response = https.return_value.getresponse.return_value.__enter__.return_value
            response.status = 200
            response.read.return_value = json.dumps({
                "Status": 0, "Answer": [{"type": 1, "data": "1.1.1.1"}, {"type": 1, "data": "10.0.0.1"}]
            }).encode()
            with self.assertRaises(Hold):
                vpn_stream._resolve("public.invalid", 3)
            https.assert_called_once_with("cloudflare-dns.com", [ipaddress.ip_address("1.1.1.1")], 3)

    def test_directory_uses_current_reader_configuration(self):
        root = Path(self.path).parent
        self.enter_patch(patch("vpn_stream.__file__", str(root / "vpn_stream.py")))
        self.enter_patch(patch("vpn_stream._resolve"))
        store = Store(root)
        self.addCleanup(store.db.close)
        directory = stream_client.Directory(store)
        config = root / "sites.json"
        store.put("stream_directory", "last", dict(sites=[dict(name="Legacy")], checked=123))
        self.assertEqual(directory.status()["sites"], [])
        url = "https://film.invalid/home"
        config.write_text(json.dumps([["Films", "Movies", url]]))
        with patch("vpn_stream.request") as outbound:
            response = outbound.return_value.__enter__.return_value
            response.status = 200
            response.headers.get_content_type.return_value = "text/html"
            html = b" " * 10800 + b"<title>Films</title>"
            response.read.side_effect = lambda limit: html[:limit]
            self.assertEqual(directory.status()["sites"][0]["status"], "untested")
            outbound.assert_not_called()
            checked = directory.status(check=True)
            self.assertEqual(checked["sites"][0]["status"], "responded")
            self.assertEqual(checked, directory.status(check=True))
            outbound.assert_called_once_with(url, timeout=4)
            config.write_text(json.dumps([["Films", "Movies", url + "/new"]]))
            self.assertEqual(directory.status()["checked"], 0)
            self.assertEqual(directory.status(check=True)["sites"][0]["address"], url + "/new")
            with patch("socket.if_nametoindex", side_effect=OSError):
                self.assertEqual(directory.status(check=True), dict(vpn=False, checked=0, sites=[]))
            self.assertEqual(outbound.call_count, 2)

    def test_invalid_directories_never_fetch(self):
        config = Path(self.path).with_name("sites.json")
        self.enter_patch(patch("vpn_stream.__file__", str(config.with_suffix(".py"))))
        self.enter_patch(patch("vpn_stream._resolve"))
        row = ["Movies", "Movies", "https://film.invalid/"]
        with patch("vpn_stream.request") as outbound:
            for raw in ["{", "{}", json.dumps([row, row]), json.dumps([row] * 21),
                        json.dumps([["Invalid", "Games", row[2]]])]+[
                            json.dumps([["Movie", "Movies", url]]) for url in (
                                "http://film.invalid/", "https://127.0.0.1/", "https://user@film.invalid/",
                                "https://film.invalid/?query=hidden", "https://film.invalid/#fragment")]:
                config.write_text(raw)
                with stream_client.channel("sites") as (meta, _):
                    self.assertTrue(meta["directory_error"])
                    self.assertEqual(meta["sites"], [])
            outbound.assert_not_called()

    def test_site_check_distinguishes_blocked_and_stopped_pages(self):
        site = dict(address="https://example.invalid/")
        for code, title, expected in [(200, "Just a moment...", "restricted"),
                                      (200, "Sorry, the website has been stopped", "unavailable"),
                                      (200, "Domain is for sale", "unavailable"),
                                      (200, "", "unavailable"), (301, "Moved", "redirect"),
                                      (403, "No", "restricted"), (200, "Movies", "responded")]:
            with patch("vpn_stream.request") as outbound:
                response = outbound.return_value.__enter__.return_value
                response.status = code
                response.headers.get_content_type.return_value = "text/html"
                response.read.return_value = f"<title>{title}</title>".encode()
                result = vpn_stream.check_site(site)
                self.assertEqual((result["code"], result["status"]), (code, expected))
                outbound.assert_called_once()

        with patch("vpn_stream.request", side_effect=TimeoutError):
            self.assertEqual(vpn_stream.check_site(site)["status"], "timeout")

    def test_range_validation(self):
        for response in (Sample(302), Sample(200), Sample(mime="text/html"),
                         Sample(span="bytes 1-4/8"), Sample(span="bytes 0-3/3")):
            with self.assertRaises(Hold):
                vpn_stream.video_meta(response, "bytes=0-3")
        self.assertEqual(vpn_stream.video_meta(Sample(span="bytes 4-7/8"), "bytes=-4")["size"], 4)

    def test_range_round_trip(self):
        @contextmanager
        def fixture(*args):
            yield Sample()
        with patch("vpn_stream.request", fixture):
            for head in (False, True):
                with stream_client.channel("video", url="https://public.invalid/a.mp4",
                                           span="bytes=0-3", head=head) as (meta, source):
                    self.assertEqual(meta, dict(span="bytes 0-3/8", size=4))
                    self.assertEqual(source.read(), b"" if head else b"test")

    def test_bad_range_never_leaves_reader(self):
        with patch("vpn_stream.request") as outbound:
            with self.assertRaises(Hold):
                with stream_client.channel("video", url="https://public.invalid/a.mp4", span="bytes=0-1,3-4"):
                    self.fail()
            outbound.assert_not_called()
