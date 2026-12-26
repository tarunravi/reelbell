import base64
import json
import unittest
from unittest.mock import patch

from catalogs import ADAPTERS
from sources import Sources
from test_sources import Store


class VideoFeeds(unittest.TestCase):
    def setUp(self):
        self.feeds = Sources(Store(), adapters=ADAPTERS)

    def source(self, kind):
        return self.feeds.add(dict(kind=kind, name="Example", url="https://feed.invalid/items"))["id"]

    @patch("sources._read")
    def test_movies(self, read):
        ident = self.source("movie-list")
        read.return_value = json.dumps({"data": {"movies": [dict(title="North", year=2024, torrents=[
            dict(size_bytes=1280, hash="A"*40, quality="1080p", seeds=42, type="Web")
        ])]}}).encode()
        movie, = self.feeds.search(ident, "North")
        self.assertIn("query_term=North", read.call_args.args[0])
        self.assertEqual(movie["title"], "North (2024) 1080p Web")
        self.assertEqual(movie["route"], "magnet:?xt=urn:btih:" + "a"*40)
        self.assertEqual(movie["seeds"], 42)

    @patch("sources._read")
    def test_video_category(self, read):
        ident = self.source("video-list")
        read.return_value = json.dumps([dict(id=i, category=c, name="City Day", info_hash="f"*40,
                                            size=700, seeders=7) for i,c in [(1, 100),(2, 205)]]).encode()
        item, = self.feeds.search(ident, "City Day")
        self.assertEqual(item["size"], 700)
        self.assertIn("cat=200", read.call_args.args[0])
        self.assertIn("q=City+Day", read.call_args.args[0])

    @patch("sources._read")
    def test_rss_with_base32_magnet(self, read):
        ident = self.source("rss")
        encoded = base64.b32encode(bytes.fromhex("ab"*20)).decode()
        read.return_value = (f"<rss><channel><item><title>North</title><link>magnet:?xt=urn:btih:{encoded}"
                             "&amp;tr=ignored</link></item></channel></rss>").encode()
        offer, = self.feeds.feed(ident)
        self.assertEqual(offer["route"], "magnet:?xt=urn:btih:" + "ab"*20)
