"""Exercise the same-origin streaming boundary with synthetic playlist resources."""
import io
from unittest import TestCase
from unittest.mock import MagicMock, patch

from services import Hold
import hls_relay as relay


NAME = "a" * 32
ROOT = "https://video.invalid/shows/main.m3u8?query=private"
MASTER = b"""#EXTM3U
#EXT-X-MEDIA:TYPE=SUBTITLES,LANGUAGE="en",NAME="English",URI="en.m3u8"
#EXT-X-STREAM-INF:BANDWIDTH=50000,SUBTITLES="subs"
mid.m3u8
"""
MEDIA = b"""#EXTM3U
#EXT-X-TARGETDURATION:10
#EXTINF:9,
segment.ts?session=private
#EXT-X-ENDLIST
"""


class Relay(TestCase):
    def setUp(self):
        relay._sessions.clear()
        self.addCleanup(relay._sessions.clear)
        self.source = MagicMock()
        self.source.resolve.return_value = ROOT
        self.handler = MagicMock()
        self.handler.command = "GET"
        self.handler.wfile = io.BytesIO()

    def read(self, token):
        relay.serve(self.handler, self.source, NAME, token)
        return self.handler.send.call_args.args[0].decode()

    @patch("stream_client.channel")
    @patch("stream_client.read_feed", side_effect=[MASTER, MEDIA, MEDIA])
    def test_stream_routes_are_relative_to_one_source(self, feed, channel):
        body = self.read("master.m3u8")
        prefix = f"/hls/{NAME}/"
        self.assertEqual(body.count(prefix), 2)
        self.assertNotIn("https:", body)
        self.assertNotIn("private", body)
        sub = relay.URI.search(body.splitlines()[1])[1].split("/")[-1]
        sub_body = self.read(sub)
        self.assertIn(prefix, sub_body)
        media = body.splitlines()[-1].split("/")[-1]
        playlist = self.read(media)
        self.assertNotIn("private", playlist)
        self.assertNotIn("segment.ts", playlist)
        token = playlist.splitlines()[-2].split("/")[-1]
        channel.return_value.__enter__.return_value = ({"size": 3}, io.BytesIO(b"abc"))
        relay.serve(self.handler, self.source, NAME, token)
        self.assertEqual(self.handler.wfile.getvalue(), b"abc")
        self.source.resolve.return_value = "https://video.invalid/new.m3u8"
        with self.assertRaises(Hold):
            relay.serve(self.handler, self.source, NAME, token)
        channel.assert_called_once()
        self.assertEqual(feed.call_count, 3)

    @patch("stream_client.read_feed")
    def test_captions_must_be_timed_and_on_the_same_host(self, feed):
        caption = self.source.indexes.caption
        caption.return_value = "https://other.invalid/show.vtt"
        with self.assertRaises(Hold):
            self.read("caption-0.vtt")
        feed.assert_not_called()
        caption.return_value = "https://video.invalid/show.vtt"
        for body in (b"WEBVTT\n\n", b"<html/>", b"WEBVTT\n\ninvalid timing"):
            feed.return_value = body
            with self.assertRaises(Hold):
                self.read("caption-0.vtt")
        feed.return_value = b"WEBVTT\n\n00:00.000 --> 00:01.000\nHi\n"
        self.assertEqual(self.read("caption-1.vtt"), feed.return_value.decode())
        caption.assert_called_with(NAME, 1)
        self.source.resolve.return_value = "https://video.invalid/show.mp4"
        self.assertEqual(self.read("caption-1.vtt"), feed.return_value.decode())
        with self.assertRaises(Hold):
            self.read("master.m3u8")

    def test_fail_closed(self):
        for body in [b"<html/>", b"#EXTM3U\n#EXTINF:2,\n", b"#EXTM3U\n#EXT-X-CONTENT-STEERING:SERVER-URI=\"x\"\n",
                     MASTER.replace(b"mid.m3u8", b"https://elsewhere.invalid/mid.m3u8"),
                     MASTER.replace(b"en.m3u8", b"http://video.invalid/no.m3u8"),
                     MASTER.replace(b"en.m3u8", b"//localhost/hidden"),
                     MEDIA.replace(b"segment.ts", b"https://127.0.0.1/hidden"),
                     MEDIA.replace(b"segment.ts", b"file:///tmp/hidden")]:
            with self.subTest(body=body), patch("stream_client.read_feed", return_value=body):
                with self.assertRaises(Hold):
                    self.read("master.m3u8")
        with self.assertRaises(Hold):
            self.read("b"*32 + ".bin")

    @patch("stream_client.read_feed", return_value=MEDIA)
    def test_expiry(self, _):
        token = self.read("master.m3u8").splitlines()[-2].split("/")[-1]
        with patch("hls_relay.time.monotonic", return_value=1e12), self.assertRaises(Hold):
            self.read(token)
