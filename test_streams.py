"""Streaming fixtures use a disposable private database and no outbound connections."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from cuehouse import Store
from services import Hold
from streams import FEED_LIMIT, MAX_ITEMS, Streams

BASE = "https://videos.invalid"
FEED = dict(name="Festival", kind="feed", url=BASE + "/films/rss?auth=private")
LINK = BASE + "/reel.MP4?signature=private&expires=150"


def rss(*rows):
    return ('<rss><channel>' + ''.join('<item><title>' + title + '</title>' + node + '</item>'
            for title, node in rows) + '</channel></rss>').encode()


class StreamTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = Store(Path(tmp.name))
        self.addCleanup(self.store.db.close)
        self.read = Mock(return_value=rss(("North", '<enclosure url="/north.mp4"/>')))
        self.streams = Streams(self.store, self.read)

    def test_archive_episodes(self):
        source = dict(kind="archive", name="Archive", url="https://archive.org/details/orbit")
        data = dict(metadata=dict(title="Orbit", language="eng"), dir="/1/items/orbit",
                    d1="ia123.us.archive.org", files=[dict(name="Season 9 Episode 01.mp4", height="1080"),
                                                      dict(name="../S09E02.mp4", height="720")])
        self.read.return_value = json.dumps(data).encode()
        row = self.streams.add(source)
        item, = self.streams.items()
        self.assertEqual(item["title"], "Orbit S09E01 English Dub 1080p")
        self.assertTrue(self.streams.resolve(item["id"]).endswith("Season%209%20Episode%2001.mp4"))
        self.read.return_value = json.dumps(dict(data, d1="other.invalid")).encode()
        with self.assertRaises(Hold):
            self.streams.refresh(row["id"])

    def test_direct_lifecycle(self):
        video = dict(name="North", kind="video", url=LINK)
        row = self.streams.add(video)
        self.assertEqual(row, dict(name="North", kind="video", id=row["id"], count=1, error=""))
        item, = self.streams.items()
        self.assertEqual(item, dict(id=item["id"], title="North", source="North",
                                    kind="Stream", episode="", year=""))
        self.assertEqual(self.streams.refresh(row["id"]), row)
        self.assertEqual(Streams(self.store, self.read).resolve(item["id"]), LINK)
        self.read.assert_not_called()
        self.assertEqual(self.store.all("sources"), {})
        self.assertEqual(self.store.all("requests"), {})
        with self.assertRaises(Hold):
            self.streams.resolve(row["id"])
        self.assertEqual(self.streams.remove(row["id"]), {"ok": True})
        self.assertEqual(self.streams.items(), [])
        with self.assertRaises(Hold):
            self.streams.resolve(item["id"])

    def test_direct_hls_stays_on_server(self):
        url = BASE + "/playlist.m3u8?signature=private"
        self.streams.add(dict(name="North English Sub", kind="hls", url=url))
        item, = self.streams.items()
        self.assertTrue(item["hls"])
        self.assertNotIn("private", str(item))
        self.assertEqual(self.streams.resolve(item["id"]), url)
        for invalid in ["http://example.org/watch.m3u8", BASE + "/player", BASE + "/movie.mp4"]:
            with self.assertRaises(Hold):
                self.streams.add(dict(name="Other", kind="hls", url=invalid))

    def test_rss(self):
        self.read.return_value = rss(
            ("Wind", '<enclosure url="/wind.m3u8" type="video/mp4"/>'),
            ("Ice", '<enclosure url="/ice.mp4" type="application/x-bittorrent"/>'),
            ("Sea", '<enclosure url="/sea.mp4" type="application/x-mpegURL"/>'),
            ("Land", '<enclosure url="/land.torrent"/>'),
            ("Grove", '<enclosure url="//other.invalid/grove.mp4"/>'),
            ("Moon", '<enclosure url="https://127.0.0.1/moon.mp4"/>'),
            ("Stars", '<enclosure url="https://user@videos.invalid/stars.mp4"/>'),
            ("Clouds", '<enclosure url="http://videos.invalid/clouds.mp4"/>'),
            ("https://private.invalid/", '<enclosure url="/unsafe.mp4"/>'),
            ("Sun", '<enclosure url="/sun.mp3"/><enclosure url="reel?token=private" type="Video/MP4; codecs=a"/>'),
            ("Lake", '<enclosure url="/lake.mp4?sig=private&amp;expires=120"/>'),
            ("Lake copy", '<enclosure url="/lake.mp4?sig=private&amp;expires=120"/>'))
        row = self.streams.add(FEED)
        self.read.assert_called_once_with(FEED["url"], FEED_LIMIT)
        self.assertEqual(row["count"], 2)
        sun, lake = self.streams.items()
        self.assertEqual(sun["title"], "Sun")
        self.assertEqual(self.streams.resolve(sun["id"]), BASE + "/films/reel?token=private")
        self.assertEqual(self.streams.resolve(lake["id"]), BASE + "/lake.mp4?sig=private&expires=120")
        self.assertNotRegex(json.dumps([self.streams.list(), self.streams.items(), row]),
                            "private|invalid|url|token")

    def test_atom_refresh_and_retirement(self):
        row = self.streams.add(FEED)
        old, = self.streams.items()
        self.read.side_effect = Hold("injected private error from " + LINK)
        with self.assertRaises(Hold) as failure:
            self.streams.refresh(row["id"])
        self.assertNotIn("private", str(failure.exception))
        self.assertEqual(self.streams.list()[0]["error"], str(failure.exception))
        self.assertEqual(self.streams.resolve(old["id"]), BASE + "/north.mp4")
        self.read.side_effect = None
        self.read.return_value = b"""<feed xmlns="http://www.w3.org/2005/Atom">
          <entry><title>Clouds</title><link href="/page" rel="alternate"/>
             <link href="/clouds.mp4" type="video/mp4" rel="enclosure"/></entry></feed>"""
        self.assertEqual(self.streams.refresh(row["id"])["error"], "")
        item, = self.streams.items()
        self.assertEqual(self.streams.resolve(item["id"]), BASE + "/clouds.mp4")
        with self.assertRaises(Hold):
            self.streams.resolve(old["id"])

    def test_reject_inputs_before_io(self):
        for url in ["file:///a.mp4", "http://videos.invalid/a.mp4", "https://user@videos.invalid/a.mp4",
                    "https://[::1]/a.mp4", "https://videos.invalid:81/a.mp4", "https://10.0.2.1/a.mp4",
                    BASE + "/a.mp4#secret", BASE + "/" + "z" * 4100]:
            with self.assertRaises(Hold):
                self.streams.add(dict(FEED, url=url))
        for suffix in ["/a.mp4.m3u8", "/a.mpd", "/watch?name=x.mp4", "/a.torrent"]:
            with self.assertRaises(Hold):
                self.streams.add(dict(FEED, kind="video", url=BASE + suffix))
        for name in ["", "  ", "k" * 32, "name?key=secret", "<b>unsafe</b>", "token\nvalue"]:
            with self.assertRaises(Hold):
                self.streams.add(dict(FEED, name=name))
        self.read.assert_not_called()

    def test_bad_xml(self):
        for payload in [b"<rss>x", b"\x00", b"\xff", b"<html/>", b" " * (FEED_LIMIT + 1),
                        b'<!DOCTYPE rss [<!ENTITY e "text">]><rss/>',
                        rss(("Day", '<enclosure url="https://other.invalid/day.mp4"/>'))]:
            self.read.return_value = payload
            with self.assertRaises(Hold):
                self.streams.add(FEED)
        self.assertEqual(self.streams.list(), [])

    def test_limits_and_duplicates(self):
        self.read.return_value = rss(*[(f"Film {n}", f'<enclosure url="/{n}.mp4"/>')
                                       for n in range(MAX_ITEMS + 1)])
        self.assertEqual(self.streams.add(FEED)["count"], MAX_ITEMS)
        with self.assertRaises(Hold):
            self.streams.add(dict(FEED, name="Different"))
        with self.assertRaises(Hold):
            self.streams.add(dict(FEED, name="festival", url=BASE + "/other.xml"))
        with patch("streams.MAX_SOURCES", 1), self.assertRaises(Hold):
            self.streams.add(dict(FEED, name="B", url=BASE + "/other.xml"))
        self.read.assert_called_once()

    def test_remove_during_refresh(self):
        row = self.streams.add(FEED)

        def remove(*args):
            self.streams.remove(row["id"])
            return rss(("West", '<enclosure url="/west.mp4"/>'))

        self.read.side_effect = remove
        with self.assertRaises(Hold):
            self.streams.refresh(row["id"])
        self.assertEqual(self.streams.list(), [])
