"""Disconnected episode guide, identity and cross-index routing tests."""
import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import Mock, call, patch

import episode_guide
from cuehouse import Store
from services import Hold
from streams import Streams


def metadata():
    return dict(mappings=dict(anilist_id=12345, imdb_id="tt0123456", kitsu_id=54321),
                episodes={"8": dict(episodeNumber=8, seasonNumber=2,
                                    title={"en": "A Pilot" + chr(96) + "s Map", "ja": "Other"},
                                    image="https://other.invalid/art?token=private")})


TV_TITLE = "The Exiled Heavy Knight Knows How to Game the System"
TV_META = dict(id="tt33334216", name=TV_TITLE, type="series", moviedb_id=270603, tvdb_id=453028)


def television():
    raw = metadata()
    raw["titles"] = {"en": TV_TITLE}
    raw["mappings"].update(type="TV", imdb_id=None, anilist_id=180136, themoviedb_id="270603", thetvdb_id=453028)
    return raw


def encode(value):
    return json.dumps(value).encode()


SELECT = dict(id=12345, title="Blue Hill", season=2, episode=8)


class GuideTests(unittest.TestCase):
    def test_season_stills_and_dates(self):
        meta = dict(TV_META, videos=[dict(name="Snow", season=n, number=2, tvdb_id=42,
                     firstAired="2025-10-04T00:00:00Z", overview="A journey.") for n in (1, 2)])
        with patch("episode_guide._cinemeta", return_value=dict(meta=meta)):
            result = episode_guide.television(TV_META["id"], 2)
        self.assertEqual(result["2"]["season"], 2)
        self.assertEqual(result["2"]["date"], "2025-10-04")
        self.assertNotIn("https", str(result))
        token = result["2"]["still"].split("/")[-1]
        with patch("stream_client.read_feed", return_value=b"not an image"):
            with self.assertRaises(Hold):
                episode_guide.still(token)
        with patch("stream_client.read_feed", return_value=b"\xff\xd8\xffstill"):
            self.assertEqual(episode_guide.still(token)[1], "image/jpeg")


    def setUp(self):
        self.patch = patch("stream_client.read_guide", return_value=encode(metadata()))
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
        self.read.assert_called_once_with(12345, 8 * 1024 * 1024)

    def test_large_guides_keep_verified_absolute_numbers_without_titles(self):
        raw = metadata()
        raw["episodes"] = {
            "63": dict(episodeNumber=3, seasonNumber=5, absoluteEpisodeNumber=63),
            "8": dict(episodeNumber=8, seasonNumber=2, absoluteEpisodeNumber="178", title={"en": "Episode 8"}),
            "9": dict(episodeNumber=7, seasonNumber=2, absoluteEpisodeNumber=179, title={"en": "Wrong"}),
            "10": dict(episodeNumber=10, seasonNumber=2, absoluteEpisodeNumber=True),
            "11": dict(episodeNumber=11, seasonNumber=2, absoluteEpisodeNumber=10000),
            "12": dict(episodeNumber=0, seasonNumber=2, absoluteEpisodeNumber=12),
        }
        raw["unused"] = "x" * (1024 * 1024)
        self.read.return_value = encode(raw)
        self.assertEqual(episode_guide.guide(12345)["episodes"], {
            "63": dict(episode=3, season=5, absolute=63, title=""),
            "8": dict(episode=8, season=2, absolute=178, title=""),
        })
        with self.assertRaises(Hold):
            episode_guide._parse(b"x" * (episode_guide.LIMIT + 1), 12345)

    @patch("stream_client.read_feed")
    def test_missing_imdb_requires_exact_series_and_cross_ids(self, feed):
        raw = television()
        del raw["mappings"]["imdb_id"]
        self.read.return_value = encode(raw)
        feed.side_effect = [encode(dict(metas=[dict(TV_META, type="movie"), TV_META])), encode(dict(meta=TV_META))]
        guide = episode_guide.guide(180136)
        self.assertEqual(guide["imdb"], "tt33334216")
        self.assertEqual(guide["kitsu"], 54321)
        self.assertEqual(guide, episode_guide.guide(180136))
        self.assertEqual(feed.call_args_list, [
            call("https://v3-cinemeta.strem.io/catalog/series/top/search="
                 "The%20Exiled%20Heavy%20Knight%20Knows%20How%20to%20Game%20the%20System.json", 1024**2),
            call("https://v3-cinemeta.strem.io/meta/series/tt33334216.json", 1024**2)])

    @patch("stream_client.read_feed")
    def test_missing_imdb_rejects_untrusted_input_before_search(self, feed):
        for fields in (dict(type="OVA"), dict(type=None), dict(imdb_id=""), dict(imdb_id="bad"),
                       dict(themoviedb_id=True), dict(themoviedb_id=None, thetvdb_id=None)):
            raw = television()
            raw["mappings"].update(fields)
            self.read.return_value = encode(raw)
            episode_guide._cache.clear()
            self.assertIsNone(episode_guide.guide(180136)["imdb"])
        self.read.return_value = encode(dict(television(), titles={"en": "https://invalid.example/path"}))
        episode_guide._cache.clear()
        self.assertIsNone(episode_guide.guide(180136)["imdb"])
        feed.assert_not_called()

    @patch("stream_client.read_feed")
    def test_missing_imdb_rejects_ambiguity_mismatch_and_feed_failures(self, feed):
        self.read.return_value = encode(television())
        for candidates in ([TV_META, dict(TV_META, id="tt1111111")], [dict(TV_META, name=TV_TITLE+" II")],
                           [dict(TV_META, id="tt33334216/other")]):
            feed.reset_mock()
            feed.return_value = encode(dict(metas=candidates))
            episode_guide._cache.clear()
            self.assertIsNone(episode_guide.guide(180136)["imdb"])
            self.assertEqual(feed.call_count, 1)
        for response in [encode(dict(meta=dict(TV_META, **fields))) for fields in (
                dict(tvdb_id=1), dict(moviedb_id=None), dict(id="tt1111111"), dict(type="movie"),
                dict(name="Other"), dict(genres="invalid"))] + [TimeoutError(), b"invalid", b"x" * (1024**2 + 1)]:
            feed.side_effect = [encode(dict(metas=[TV_META])), response]
            episode_guide._cache.clear()
            result = episode_guide.guide(180136)
            self.assertIsNone(result["imdb"])
            self.assertEqual(result["kitsu"], 54321)
            self.assertIn("8", result["episodes"])

    @patch("stream_client.read_feed")
    def test_slow_imdb_fallback_still_serves_kitsu(self, feed):
        self.read.return_value = encode(television())
        finish = threading.Event()

        def delayed(*args):
            finish.wait(3)
            return encode(dict(metas=[TV_META], meta=TV_META))

        feed.side_effect = delayed
        try:
            result = episode_guide.guide(180136, timeout=.15)
            self.assertIsNone(result["imdb"])
            self.assertEqual(result["kitsu"], 54321)
        finally:
            finish.set()
        self.assertEqual(episode_guide.guide(180136)["imdb"], "tt33334216")

    def test_wrong_ids_and_private_errors_are_rejected(self):
        for invalid in ("12345?x", "tt1234567", True, None, 0, -1, "00012", 10**9):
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

    def test_empty_guide_uses_bounded_kitsu_entry_only(self):
        self.add_index("Kitsu", ["kitsu"])
        self.add_index("Series", ["tt"])
        self.read.return_value = encode(dict(metadata(), episodes={}))
        entry = dict(id=12345, episodes=8, format="ONA", status="FINISHED")
        catalog = self.sources.indexes.catalog = Mock(lock=threading.Lock())
        catalog.known_rows.return_value = [entry]
        notes = []
        self.sources.index_items(dict(SELECT, season=1, episode=9), notes=notes)
        self.assertIn("Kitsu · no compatible episode ID", notes)
        self.sources.index_items(SELECT)
        self.index.assert_not_called()
        self.index.return_value = encode(dict(streams=[]))
        notes.clear()
        self.sources.index_items(dict(SELECT, season=1), notes=notes)
        self.assertEqual(notes, ["Kitsu · no direct video", "Series · no compatible episode ID"])
        self.index.assert_called_once()
        self.assertTrue(self.index.call_args.args[0].endswith("/series/kitsu:54321:8.json"))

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

    def test_absolute_and_local_mapping_use_the_right_namespaces(self):
        self.add_index("Kitsu", ["kitsu"])
        self.add_index("Series", ["tt"])
        self.read.return_value = encode(dict(
            mappings=dict(anilist_id=21, kitsu_id=12, imdb_id="tt0388629"),
            episodes={"63": dict(seasonNumber=5, episodeNumber=3, absoluteEpisodeNumber=63)}))
        rows = self.sources.index_items(dict(SELECT, id=21, season=1, episode=63))
        self.assertEqual([r["source"] for r in rows], ["Kitsu", "Series"])
        self.assertEqual({call.args[0] for call in self.index.call_args_list}, {
            "https://index.invalid/Kitsu/stream/series/kitsu:12:63.json",
            "https://index.invalid/Series/stream/series/tt0388629:5:3.json"})

        wrong_season = self.sources.index_items(dict(SELECT, id=21, season=4, episode=63))
        self.assertEqual([r["source"] for r in wrong_season], ["Kitsu"])

        raw = metadata()
        raw["episodes"]["8"].update(absoluteEpisodeNumber=178)
        self.read.return_value = encode(raw)
        self.index.reset_mock()
        rows = self.sources.index_items(SELECT)
        self.assertEqual([r["source"] for r in rows], ["Kitsu", "Series"])
        self.assertEqual({call.args[0] for call in self.index.call_args_list}, {
            "https://index.invalid/Kitsu/stream/series/kitsu:54321:8.json",
            "https://index.invalid/Series/stream/series/tt0123456:2:8.json"})

    def test_alternate_ids_are_lazy_and_stop_on_first_usable_response(self):
        self.add_index("Both", ["kitsu", "anilist", "tt"])
        self.index.side_effect = [
            encode(dict(streams=[dict(url="https://media.invalid/notice.mp4", title="You must sign in")])),
            encode(dict(streams=[dict(url="https://media.invalid/movie.mp4", name="Legendado")])),
        ]
        first, = self.sources.index_items(SELECT)
        self.assertEqual(first["language"], "Sub · PT")
        self.assertEqual(self.sources.index_items(SELECT), [first])
        self.assertEqual([call.args[0] for call in self.index.call_args_list], [
            "https://index.invalid/Both/stream/series/anilist:12345:8.json",
            "https://index.invalid/Both/stream/series/kitsu:54321:8.json"])
        self.read.assert_called_once()

    def test_empty_or_unavailable_alternates_allow_next_declared_route(self):
        self.add_index("All", ["kitsu:", "anilist:", "tt"])
        self.index.side_effect = [
            TimeoutError("unavailable"),
            encode(dict(streams=[])),
            encode(dict(streams=[dict(url="https://media.invalid/movie.mp4", name="Dublado")])),
        ]
        first, = self.sources.index_items(SELECT)
        self.assertEqual(first["language"], "Dub · PT")
        self.assertEqual(self.sources.index_items(SELECT), [first])
        self.assertEqual([call.args[0] for call in self.index.call_args_list], [
            "https://index.invalid/All/stream/series/anilist:12345:8.json",
            "https://index.invalid/All/stream/series/kitsu:54321:8.json",
            "https://index.invalid/All/stream/series/tt0123456:2:8.json"])

    def test_slow_native_index_does_not_starve_other_sources(self):
        self.add_index("Slow", ["anilist", "kitsu"])
        self.add_index("Kitsu", ["kitsu"])
        self.add_index("Fallback", ["anilist", "tt"])
        finish = threading.Event()
        self.addCleanup(finish.set)

        def fixture(url, limit):
            if "/Slow/" in url:
                finish.wait(3)
            if "/Fallback/" in url and "anilist:" in url:
                return encode(dict(streams=[]))
            return encode(dict(streams=[dict(url="https://media.invalid/movie.mp4")]))

        self.index.side_effect = fixture
        with patch("stream_indexes.WAIT_SECONDS", .2):
            matches = self.sources.index_items(SELECT)
        finish.set()
        self.assertEqual([r["source"] for r in matches], ["Fallback", "Kitsu"])
        self.assertEqual({call.args[0] for call in self.index.call_args_list}, {
            "https://index.invalid/Slow/stream/series/anilist:12345:8.json",
            "https://index.invalid/Fallback/stream/series/anilist:12345:8.json",
            "https://index.invalid/Fallback/stream/series/tt0123456:2:8.json",
            "https://index.invalid/Kitsu/stream/series/kitsu:54321:8.json"})
        self.read.assert_called_once()

    def test_each_alternate_counts_toward_source_throttle(self):
        self.add_index("All", ["anilist", "kitsu", "tt"])
        self.index.return_value = encode(dict(streams=[]))
        raw = metadata()
        raw["episodes"] = {str(i): dict(seasonNumber=2, episodeNumber=i, absoluteEpisodeNumber=i+170)
                           for i in (8, 9, 10)}
        self.read.return_value = encode(raw)
        with patch("stream_indexes.time") as clock:
            clock.monotonic.return_value = 100
            for number in (8, 9):
                self.assertEqual(self.sources.index_items(dict(SELECT, episode=number)), [])
            with self.assertRaises(Hold):
                self.sources.index_items(dict(SELECT, episode=10))
            self.assertEqual(self.index.call_count, 6)
            clock.monotonic.return_value += 6
            self.assertEqual(self.sources.index_items(dict(SELECT, episode=10)), [])
            self.assertEqual(self.index.call_count, 9)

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
