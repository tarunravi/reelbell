import json
import socket
import threading
import unittest
from unittest.mock import patch

from browser_tunnel import destination, tunnel
from services import Hold
from watch_pages import episode_page


class Watch(unittest.TestCase):
    def test_destination(self):
        self.assertEqual(destination(b"CONNECT movie.invalid:443 HTTP/1.1\r\n\r\n"), "movie.invalid")
        for line in (b"GET /", b"CONNECT a.invalid:8080", b"CONNECT user@a.invalid:443",
                     b"CONNECT 127.0.0.1:443", b"CONNECT a.local:443"):
            with self.assertRaises(Hold):
                destination(line + b" HTTP/1.1\r\n\r\n")

    def test_relay_closes_if_vpn_fails(self):
        with patch("browser_tunnel._resolve", side_effect=Hold), patch("browser_tunnel._connect") as connect:
            client, peer = socket.socketpair()
            with peer:
                peer.sendall(b"CONNECT tv.invalid:443 HTTP/1.1\r\n\r\n")
                tunnel(client)
                self.assertIn(b"502", peer.recv(256))
                connect.assert_not_called()

    def test_relay(self):
        with patch("browser_tunnel._resolve", return_value=["public"]), patch("browser_tunnel._connect") as conn:
            client, peer = socket.socketpair()
            upstream, website = socket.socketpair()
            conn.return_value = upstream
            with peer, website:
                peer.settimeout(2)
                website.settimeout(2)
                worker = threading.Thread(target=tunnel, args=(client,))
                worker.start()
                peer.sendall(b"CONNECT video.invalid:443 HTTP/1.1\r\n\r\n")
                self.assertIn(b"200", peer.recv(256))
                peer.sendall(b"client")
                self.assertEqual(website.recv(20), b"client")
                website.sendall(b"response")
                self.assertEqual(peer.recv(20), b"response")
            worker.join(2)
            self.assertFalse(worker.is_alive())

    def test_match_exact_episode(self):
        config = dict(name="Studio", host="tv.invalid", titlePrefix="Watch")
        with patch("watch_pages.Path.exists", return_value=True), \
                patch("watch_pages.Path.read_text", return_value=json.dumps(config)), \
                patch("vpn_stream.request") as remote:
            response = remote.return_value.__enter__.return_value
            response.status = 200
            response.headers.get_content_type.return_value = "text/html"
            response.read.return_value = b"<title>Watch Frost Season 2 Episode 12 Online</title>"
            self.assertEqual(episode_page("Frost Season 2", 12)["url"], "https://tv.invalid/watch/frost-season-2/ep-12")
            self.assertEqual(episode_page("Frost Season 2", 1), {})
            self.assertEqual(episode_page("Frost Season 3", 12), {})
            response.status = 302
            self.assertEqual(episode_page("Frost Season 2", 12), {})
            with self.assertRaises(Hold):
                episode_page("Frost", "12&x")
