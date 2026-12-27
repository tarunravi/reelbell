"""Configured video fixtures only. No calls to external servers or media clients."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from email.message import Message
import io
import json
import os
from pathlib import Path
import socketserver
import tempfile
import threading
import unittest
from unittest.mock import Mock, patch

from cuehouse import Store
from services import Hold
from streams import Streams
import stream_choices as choices
import vpn_stream

BASE = "https://media.invalid/"
SERIES = dict(title="North Star", season=2, episode=3)
SAMPLE = b"\x00\x00\x00\x14ftypisom\0\0\0\0isom" + bytes(4076)


@contextmanager
def video(*args, **kwargs):
    yield dict(size=len(SAMPLE), span="bytes 0-4095/10000"), io.BytesIO(SAMPLE)


class Reader(socketserver.BaseRequestHandler):
    def handle(self):
        vpn_stream.serve(self.request)


class TestStreamChoices(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        store = Store(self.root)
        self.addCleanup(store.db.close)
        self.feed = Mock()
        self.streams = Streams(store, self.feed)
        self.addCleanup(self.streams.indexes.pool.shutdown)
        self.choices = choices.StreamChoices(self.streams)
        self.addCleanup(self.choices.pool.shutdown)

    def add(self, title, name="one"):
        return self.streams.add(dict(name=title, kind="video", url=BASE + name + ".mp4?token=private"))

    def archive_result(self, title, files, year=2001, host="dn123.us.archive.org"):
        self.feed.side_effect = [json.dumps(data).encode() for data in (
            dict(response=dict(docs=[dict(title=title, identifier="fixture", language="eng")])),
            dict(metadata=dict(title=title, language="eng", date=str(year)), d1=host, dir="/0/items/fixture",
                 files=[dict(name=name, height=height, length="1450") for name, height in files]))]

    def test_automatic_archive_movie(self):
        self.archive_result("North Star (2001)", [("trailer.mp4", 2160), ("Film.mp4", 720),
                                                  ("Film HD.mp4", 1080), ("../bad.mp4", 1080)])
        body = dict(index="archive", id="tt1234567", title="North Star", year=2001)
        with patch("stream_client.channel", side_effect=video) as channel:
            result = self.choices.find(body, dict(dub="en", sub="en"))
        self.assertEqual(channel.call_count, 2)
        self.assertEqual([row["quality"] for row in result["rows"]], ["1080p", "720p"])
        self.assertNotIn("archive.org", json.dumps(result))
        self.assertTrue(self.streams.resolve(result["rows"][0]["id"]).endswith("/Film%20HD.mp4"))

    def test_automatic_archive_episode_and_cache(self):
        self.archive_result("North Star (The Complete Series) [2001 - 2003]",
                            [("S02E03.mp4", 720), ("Season 2 Episode 04.mp4", 1080),
                             ("S02E03-E04.mp4", 1080), ("1x03.mp4", 1080)])
        body = dict(SERIES, index="archive", id=123, year=2001)
        with patch("stream_client.channel", side_effect=video):
            for ep, quality in [(3, "720p"), (4, "1080p")]:
                rows = self.choices.find(dict(body, episode=ep), dict(dub="en", sub="en"))["rows"]
                self.assertEqual([row["quality"] for row in rows], [quality])
        self.assertEqual(self.feed.call_count, 2)

    def test_automatic_archive_rejects_wrong_movie_and_host(self):
        body = dict(index="archive", id="tt1234567", title="North Star", year=2001, refresh=True)
        with patch("stream_client.channel") as channel:
            for year, host in [(1999, "ia123.us.archive.org"), (2001, "elsewhere.invalid")]:
                self.archive_result("North Star", [("Film.mp4", 1080)], year, host)
                self.assertFalse(self.choices.find(body, dict(dub="en", sub="en"))["rows"])
            self.assertFalse(self.choices.find(body, dict(dub="off", sub="en"))["rows"])
            channel.assert_not_called()

    def test_exact_episode_only(self):
        for i, tag in enumerate(("S02E03-04", "S01E03", "S02E04", "S02", "Movie", "S02E03 Trailer",
                                 "S02E03E04", "New S02E03", "Episode 3", "3rd Season - 03")):
            self.add("North Star " + tag, str(i))
        self.add("North Star S02E03 (English Dub) 1080p")
        self.add("Northern Lights 2nd Season - 03 [Sub]", "two")
        with patch("stream_client.channel", side_effect=video) as channel:
            report = self.choices.find(dict(SERIES, aliases=["Northern Lights"]))
        self.assertEqual(channel.call_count, 2)
        self.assertEqual({(r["episode"], r["language"], r["quality"]) for r in report["rows"]},
                         {("S02E03", "Dub", "1080p"), ("S02E03", "Sub", "Unknown")})
        self.assertNotRegex(json.dumps(report), "private|invalid|token|https")
        for call in channel.call_args_list:
            self.assertEqual(call.args, ("video",))
            self.assertEqual(call.kwargs["span"], "bytes=0-4095")
            self.assertFalse(call.kwargs["head"])

    def test_movie_remakes_and_unknown_edition(self):
        self.add("North Star 2024 [Sub]")
        self.add("North Star 1986", "two")
        self.add("North Star 2024 S02E03", "three")
        self.add("North Star 2024 Movie Trailer", "four")
        with patch("stream_client.channel", side_effect=video) as channel:
            self.assertEqual(self.choices.find(dict(title="North Star"))["rows"], [])
            report = self.choices.find(dict(title="North Star", year=2024))
        self.assertEqual(channel.call_count, 1)
        self.assertEqual(report["rows"][0]["year"], 2024)

    def test_index_playlist_probed_via_relay_and_failure_redacted(self):
        self.feed.return_value = b'{"types":["series"],"resources":["stream"]}'
        self.streams.add(dict(name="HLS index", kind="index", url=BASE + "manifest.json"))
        master = BASE + "master.M3U8?token=private"
        self.feed.return_value = json.dumps({"streams": [
            dict(url=master, behaviorHints=dict(notWebReady=True), title="Dubbed 720p")
        ]}).encode()
        payload = dict(SERIES, id="tt12345678")
        with patch("stream_client.channel", side_effect=video) as segment, patch("stream_client.read_feed") as reader:
            reader.side_effect = [
                b"#EXTM3U\n#EXT-X-STREAM-INF:BANDWIDTH=1000000\nvideo.m3u8\n",
                b"#EXTM3U\n#EXT-X-TARGETDURATION:10\n#EXTINF:10,\nvideo.ts\n#EXT-X-ENDLIST\n"
            ]
            row, = self.choices.find(payload)["rows"]
            self.assertEqual([c.args[0] for c in reader.call_args_list], [master, BASE + "video.m3u8"])
            self.assertTrue(row["hls"] and row["ok"])
            self.assertGreaterEqual(row["ms"], 1)
            self.assertEqual((row["language"], row["quality"]), ("Dub", "720p"))
            self.assertEqual(self.choices.find(payload)["rows"], [row])
            reader.side_effect = Hold(master)
            failed, = self.choices.find(dict(payload, refresh=True))["rows"]
            self.assertTrue(failed["hls"])
            self.assertFalse(failed["ok"])
            self.assertIn("HLS", failed["error"])
            self.assertNotRegex(json.dumps([row, failed]), "https|private|invalid")
            segment.assert_called_once_with("segment", url=BASE + "video.ts")

    def test_tiny_hls_segment_is_unavailable(self):
        @contextmanager
        def tiny(*args, **kwargs):
            yield {"size": 72}, io.BytesIO(bytes(72))
        playlist = b"#EXTM3U\n#EXTINF:10,\nvideo.ts\n#EXT-X-ENDLIST\n"
        with patch("stream_client.channel", tiny), patch("stream_client.read_feed", return_value=playlist):
            with self.assertRaises(Hold):
                choices.check_playlist("tiny", BASE + "index.m3u8")

    def test_feed_ids_changed_or_removed(self):
        self.feed.return_value = b"""<rss><channel>
        <item><title>S02E03 [Sub]</title><enclosure url="old.mp4"/></item></channel></rss>"""
        feed = self.streams.add(dict(name="North Star", kind="feed", url=BASE + "feed"))
        with patch("stream_client.channel", side_effect=video) as channel:
            first = self.choices.find(SERIES)["rows"][0]
            self.feed.return_value = b"""<feed xmlns="http://www.w3.org/2005/Atom">
              <entry><title>North Star 2x03 [Dub]</title><link href="new.mp4" rel="enclosure"/></entry></feed>"""
            self.streams.refresh(feed["id"])
            second = self.choices.find(SERIES)["rows"][0]
            self.assertNotEqual(first["id"], second["id"])
            self.assertEqual(second["language"], "Dub")
            self.assertEqual(channel.call_count, 2)
            self.streams.remove(feed["id"])
            self.assertFalse(self.choices.find(SERIES)["rows"])

    def test_cache_latency_and_refresh(self):
        for i in (1, 2, 3):
            self.add(f"North Star S02E03 Source {i}", str(i))

        def measure(streams, ident):
            url = streams.resolve(ident)
            if url.startswith(BASE + "1"):
                raise Hold(url)
            return choices._status(ms=30 if url.startswith(BASE + "2") else 15)

        with patch.object(choices, "_probe", side_effect=measure) as probe:
            report = self.choices.find(SERIES)
            self.assertEqual([r["ms"] for r in report["rows"]], [15, 30, None])
            self.assertTrue(report["rows"][-1]["error"])
            self.assertNotIn("private", json.dumps(report))
            self.assertEqual(self.choices.find(SERIES), report)
            self.assertEqual(probe.call_count, 3)
            self.choices.find(dict(SERIES, refresh=True))
            self.assertEqual(probe.call_count, 6)

    def test_invalid_selection_cannot_supply_address(self):
        with patch("stream_client.channel") as channel:
            for bad in (dict(url=BASE), dict(title="North Star", season=2), dict(SERIES, refresh="true"),
                        dict(SERIES, url=BASE), dict(SERIES, aliases=[1])):
                with self.assertRaises(Hold):
                    self.choices.find(bad)
            channel.assert_not_called()

    def test_probe_rejects_missing_vpn_and_bad_samples(self):
        self.add("North Star S02E03")
        with patch.dict(os.environ, CUEHOUSE_VPN_SOCKET=""):
            self.assertFalse(self.choices.find(SERIES)["rows"][0]["ok"])
        for span, data in (("bytes 1-4096/9000", SAMPLE), ("bytes 0-4095/9000", b"short"),
                           ("bytes 0-4095/9000", b"<html>" + bytes(4090))):
            @contextmanager
            def bad(*args, **kwargs):
                yield dict(span=span, size=4096), io.BytesIO(data)
            with patch("stream_client.channel", bad):
                result = self.choices.find(dict(SERIES, refresh=True))
            self.assertTrue(result["rows"][0]["error"])
            self.assertFalse(result["rows"][0]["ok"])

    def test_unfinished_media_data_box_does_not_pass_as_a_movie(self):
        self.add("North Star S02E03")
        prefix = SAMPLE[:20] + (8).to_bytes(4, "big") + b"free"
        unbounded = bytes(4) + b"mdat"
        missing = prefix + unbounded
        @contextmanager
        def video(*args, **kwargs):
            yield dict(span="bytes 0-4095/9000", size=4096), io.BytesIO(missing.ljust(4096, bytes(1)))
        with patch("stream_client.channel", video):
            row, = self.choices.find(SERIES)["rows"]
            self.assertFalse(row["ok"])
            self.assertIn("metadata", row["error"])
        # Normal files may place moov before or after the initial media data.
        self.assertFalse(choices._missing_movie_box(prefix + (8).to_bytes(4, "big") + b"moov" + unbounded, 9000))
        self.assertFalse(choices._missing_movie_box(prefix + (5000).to_bytes(4, "big") + b"mdat", 9000))
        extended = prefix + (1).to_bytes(4, "big") + b"mdat"
        self.assertFalse(choices._missing_movie_box(extended + (5000).to_bytes(8, "big"), 9000))
        self.assertTrue(choices._missing_movie_box(extended + (9000 - len(prefix)).to_bytes(8, "big"), 9000))

    def test_reader_round_trip(self):
        self.add("North Star S02E03")
        path = str(self.root / "vpn.sock")
        reader = socketserver.UnixStreamServer(path, Reader)
        threading.Thread(target=reader.serve_forever, args=(.02,), daemon=True).start()
        self.addCleanup(reader.server_close)
        self.addCleanup(reader.shutdown)

        @contextmanager
        def fixture(url, span):
            self.assertEqual(span, "bytes=0-4095")
            response = io.BytesIO(SAMPLE)
            response.status = 206
            response.length = len(SAMPLE)
            response.headers = Message()
            response.headers["Content-Type"] = "video/mp4"
            response.headers["Content-Range"] = "bytes 0-4095/10000"
            response.getheader = response.headers.get
            yield response

        with patch.dict(os.environ, CUEHOUSE_VPN_SOCKET=path), patch("socket.if_nametoindex", return_value=2), \
                patch("vpn_stream.request", fixture):
            self.assertTrue(self.choices.find(SERIES)["rows"][0]["ok"])

    def test_saved_link_survives_many_feed_matches(self):
        self.feed.return_value = ("<rss><channel>" + "".join(
            f'<item><title>North Star S02E03 1080p</title><enclosure url="{i}.mp4"/></item>'
            for i in range(20)) + "</channel></rss>").encode()
        self.streams.add(dict(name="One feed", kind="feed", url=BASE + "feed"))
        self.add("North Star S02E03 [Sub + Dub]")
        with patch("stream_client.channel", side_effect=video):
            report = self.choices.find(SERIES)
        self.assertEqual(len(report["rows"]), choices.LIMIT)
        self.assertIn("Sub + Dub", [r["language"] for r in report["rows"]])

    def test_index_catalog_and_direct_choices(self):
        self.add("North Star S02E03 (Dub)")
        rows = [dict(id=f"{i:032x}", title="Already matched video", language="Sub",
                     source="Festival", url=BASE + f"item-{i}.mp4?token=private") for i in range(15)]
        self.streams.index_items = Mock(return_value=rows)
        self.streams.current_index_items = Mock(return_value=rows)
        original = self.streams.resolve
        indexed_urls = {row["id"]: row["url"] for row in rows}
        self.streams.resolve = lambda i: indexed_urls[i] if i in indexed_urls else original(i)
        with patch("stream_client.channel", side_effect=video) as channel:
            report = self.choices.find(dict(SERIES, id="tt12345678"))
            self.streams.index_items.assert_called_once_with(dict(SERIES, id="tt12345678"))
            self.assertEqual(channel.call_count, choices.LIMIT)
            self.assertEqual({row["language"] for row in report["rows"]}, {"Sub", "Dub"})
            self.assertNotRegex(json.dumps(report), "invalid|token|https")
            self.streams.current_index_items.return_value = []
            report = self.choices.find(dict(SERIES, id=123456))
            self.assertEqual([row["language"] for row in report["rows"]], ["Dub"])

    def test_index_error_preserves_direct_check_and_hides_details(self):
        self.add("North Star S02E03")
        self.streams.index_items = Mock(side_effect=Hold(BASE + "?secret"))
        with patch("stream_client.channel", side_effect=video):
            self.assertTrue(self.choices.find(SERIES)["rows"][0]["ok"])
            self.streams.index_items.assert_not_called()
            for value in (True, None, 0, "tt123", "https://outside.invalid", "../test"):
                with self.assertRaises(Hold):
                    self.choices.find(dict(SERIES, id=value))
            self.streams.index_items.assert_not_called()
            report = self.choices.find(dict(SERIES, id=1))
            self.assertIn("indexes", report["message"])
            self.assertNotRegex(json.dumps(report), "secret|invalid|https")
            self.assertTrue(report["rows"][0]["ok"])

    def test_concurrent_refresh_shares_bounded_checks(self):
        for i in range(16):
            self.add(f"North Star S02E03 Source {i}", str(i))
        gate = threading.Event()
        ready = threading.Event()

        def measure(streams, ident):
            if probe.call_count >= 4:
                ready.set()
            gate.wait(3)
            return choices._status(ms=10)

        with patch.object(choices, "_probe", side_effect=measure) as probe, \
                patch.object(choices, "TIMEOUT", .2), ThreadPoolExecutor(2) as pool:
            try:
                task = pool.submit(self.choices.find, SERIES)
                self.assertTrue(ready.wait(1))
                second = self.choices.find(dict(SERIES, refresh=True))
                self.assertEqual(probe.call_count, 4)
                self.assertEqual(len(second["rows"]), choices.LIMIT)
                self.assertEqual(len(task.result()["rows"]), choices.LIMIT)
                self.assertTrue(all(not row["ok"] for row in second["rows"]))
            finally:
                gate.set()
                self.choices.pool.shutdown()
            self.assertEqual(probe.call_count, choices.LIMIT)
