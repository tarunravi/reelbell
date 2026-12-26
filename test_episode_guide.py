"""Disconnected episode guide, identity and cross-index routing tests."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

import episode_guide
from cuehouse import Store
from services import Hold
from streams import Streams


def metadata():
    return dict(mappings=dict(anilist_id=12345, imdb_id="tt0123456", kitsu_id=54321),
                episodes={"8": dict(episodeNumber=8, seasonNumber=2,
                                    title={"en": "A Pilot" + chr(96) + "s Map", "ja": "Other"},
                                    image="https://other.invalid/art?token=private")})


def encode(value):
    return json.dumps(value).encode()


SELECT = dict(id=12345, title="Blue Hill", season=2, episode=8)


class GuideTests(unittest.TestCase):
    def setUp(self):
        self.patch = patch("stream_client.read_feed", return_value=encode(metadata()))
        self.read = self.patch.start()
        self.addCleanup(self.patch.stop)
        self.addCleanup(episode_guide._cache.clear)
        episode_guide._cache.clear()
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        store = Store(Path(root.name))
        self.addCleanup(store.db.close)
        self.index = Mock()
        self.sources = Streams(store, self.index)
        self.addCleanup(self.sources.indexes.pool.shutdown)

    def add_index(self, name, prefixes=None):
        resource = dict(name="stream", types=["series"])
        if prefixes is not None:
            resource["idPrefixes"] = prefixes
        self.index.return_value = encode(dict(resources=[resource]))
        self.sources.add(dict(kind="index", name=name, url=f"https://index.invalid/{name}/manifest.json"))
        self.index.reset_mock()
        self.index.return_value = encode(dict(streams=[dict(url="https://media.invalid/movie.mp4")]))

    def test_only_verified_and_sanitized_metadata_is_cached(self):
        raw = metadata()
        for i, title in enumerate(["", "http://untrusted.invalid/media", "Episode 3", "<script>",
                                   "ok\u202e", "Private.invalid/title", "TBA"], start=1):
            raw["episodes"][str(i)] = dict(seasonNumber=2, episodeNumber=i, title={"en": title})
        raw["episodes"]["9"] = raw["episodes"]["8"]
        raw["episodes"]["S1"] = raw["episodes"]["8"]
        self.read.return_value = encode(raw)
        result = episode_guide.guide("12345")
        self.assertEqual(result, dict(imdb="tt0123456", kitsu=54321, episodes={
            "8": dict(episode=8, season=2, title="A Pilot’s Map")}))
        result["episodes"]["8"]["season"] = 3
        self.assertEqual(episode_guide.guide(12345)["episodes"]["8"]["season"], 2)
        self.read.assert_called_once_with("https://api.ani.zip/mappings?anilist_id=12345", episode_guide.LIMIT)

    def test_wrong_ids_and_private_errors_are_rejected(self):
        for invalid in ("12345?x", "tt1234567", True, None, 0, -1, "00012"):
            with self.assertRaises(Hold):
                episode_guide.guide(invalid)
        self.read.assert_not_called()
        self.read.side_effect = [encode(metadata()), TimeoutError("private URL"), b"{}"]
        for ident in (100, 101, 102, 100):
            with self.assertRaises(Hold) as error:
                episode_guide.guide(ident)
            self.assertNotIn("private", str(error.exception))
        self.assertEqual(self.read.call_count, 3)

    def test_limits_and_positive_ttl(self):
        with patch("episode_guide.time") as clock:
            clock.monotonic.return_value = 5
            episode_guide.guide(12345)
            clock.monotonic.return_value = 1000
            episode_guide.guide(12345)
            self.assertEqual(self.read.call_count, 2)
            for ident in range(1, 36):
                with self.assertRaises(Hold):
                    episode_guide.guide(ident)
            self.assertLessEqual(len(episode_guide._cache), 32)

    def test_declared_routes_only(self):
        self.add_index("Default")
        self.add_index("Anime", ["tt", "anilist:", "kitsu:"])
        self.sources.index_items(SELECT)
        self.read.assert_not_called()
        self.assertEqual(self.index.call_args.args[0], "https://index.invalid/Anime/stream/series/anilist:12345:8.json")
        self.add_index("Series", ["tt"])
        self.add_index("Kitsu", ["kitsu:"])
        matches = self.sources.index_items(SELECT)
        self.assertEqual({m["source"] for m in matches}, {"Anime", "Series", "Kitsu"})
        self.assertEqual({call.args[0] for call in self.index.call_args_list}, {
            "https://index.invalid/Series/stream/series/tt0123456:2:8.json",
            "https://index.invalid/Kitsu/stream/series/kitsu:54321:8.json"})
        self.read.assert_called_once()

    def test_mismatched_season_missing_episode_and_forged_ids_never_remap(self):
        self.add_index("Series", ["tt"])
        self.assertEqual(self.sources.index_items(dict(SELECT, season=3)), [])
        self.assertEqual(self.sources.index_items(dict(SELECT, episode=9)), [])
        self.assertEqual(self.sources.index_items(dict(SELECT, id=999, imdb="tt0123456")), [])
        self.index.assert_not_called()
        raw = metadata()
        raw["mappings"].update(imdb_id="tt0123456/other", kitsu_id=True)
        self.read.return_value = encode(raw)
        episode_guide._cache.clear()
        self.add_index("Kitsu", ["kitsu:"])
        self.assertEqual(self.sources.index_items(SELECT), [])
        self.index.assert_not_called()

    def test_unavailable_guide_preserves_direct_ids(self):
        self.add_index("Native", ["anilist:"])
        self.add_index("Series", ["tt"])
        self.read.side_effect = Hold("unavailable")
        self.assertEqual([r["source"] for r in self.sources.index_items(SELECT)], ["Native"])
        self.assertEqual([r["source"] for r in self.sources.index_items(dict(SELECT, id="tt0123456"))], ["Series"])
        self.read.assert_called_once()
