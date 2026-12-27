"""Episode request fixtures, with an in-memory ledger and no network or client."""
from concurrent.futures import ThreadPoolExecutor
import json
import threading
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit
import unittest
from unittest.mock import Mock, patch

from cuehouse import Cuehouse
import episode_guide
from requests_db import Requests
from services import Hold
from sources import Sources
from stream_client import Catalog
from test_picks import offer
from test_sources import Store, rss


class TestDownloadLookup(unittest.TestCase):
    def setUp(self):
        self.app = SimpleNamespace(store=Store(), library={}, find_episode=Mock(return_value=[]),
                                   recent=Mock(return_value=[]), search=Mock(return_value=[]),
                                   preflight=Mock(side_effect=Hold("Fixture: no submission.")), confirm=Mock())
        self.requests = Requests(self.app)
        self.spec = dict(title="One Piece", kind="episode", season=1, episode=63,
                         animeId=21, seriesYear=1999, quality="1080p")

    def tearDown(self):
        self.app.confirm.assert_not_called()

    def process(self, row):
        self.requests.process(row["id"])
        return self.requests.rows()[row["id"]]

    def test_saved_identity_and_validation(self):
        row = self.requests.create(self.spec)
        self.assertEqual((row["animeId"], row["seriesYear"]), (21, 1999))
        self.assertEqual(self.requests.create(self.spec)["id"], row["id"])
        for change in (dict(animeId=100123), dict(animeId=None, seriesYear=2023)):
            self.assertNotEqual(self.requests.create(dict(self.spec, **change))["id"], row["id"])
        for change in (dict(animeId=True), dict(animeId=-1), dict(animeId="21"), dict(animeId=2**31),
                       dict(seriesYear=1888), dict(seriesYear=2100), dict(year=2023)):
            with self.assertRaises(Hold):
                self.requests.create(dict(self.spec, **change))

    def test_retry_uses_same_identity_and_preserves_checks(self):
        row = self.process(self.requests.create(self.spec))
        self.assertEqual(row["state"], "waiting")
        self.app.preflight.assert_not_called()
        self.app.find_episode.return_value = [offer("One Piece S05E03 [1080p]")]
        result = self.process(self.requests.change(row["id"], cancel=False))
        spec, = self.app.find_episode.call_args.args
        self.assertEqual({k: spec[k] for k in self.spec}, self.spec)
        self.app.preflight.assert_called_once_with(self.app.find_episode.return_value[0])
        self.assertEqual(result["state"], "review")
        self.assertIn("Fixture", result["message"])
        self.app.search.assert_not_called()

    def test_alias_retry_deduplicates_and_never_retries_a_write(self):
        a = offer("One Piece 063 [1080p]")
        b = dict(a, title="Alternate 063 [1080p]", route="other")
        self.app.find_episode.side_effect = [[a], [a, b]]
        self.app.preflight.side_effect = [Hold("Name mismatch"), {"ticket":"ok"}]
        self.app.confirm.side_effect = Hold("Submission uncertain")
        row = self.process(self.requests.create(self.spec))
        self.app.confirm.assert_called_once_with("ok", row["id"])
        self.app.confirm.reset_mock()
        self.assertEqual(row["attempts"][0]["reason"], "Name mismatch")
        self.assertEqual(row["state"], "review")
        self.assertEqual(self.app.preflight.call_count, 2)

    def test_manual_requests_keep_explicit_year_and_ambiguity_checks(self):
        self.app.find_episode.return_value = [offer("Snow 1999 S01E01"), offer("Snow 2023 S01E01")]
        spec = dict(title="Snow", kind="episode", season=1, episode=1)
        self.assertEqual(self.process(self.requests.create(spec))["state"], "review")
        self.assertEqual(self.process(self.requests.create(dict(spec, year=2002)))["state"], "waiting")
        self.app.preflight.assert_not_called()

    def test_series_skips_remapping_and_ranked_failure_checks_alternates(self):
        self.process(self.requests.create(self.spec, parent="fixture"))
        self.app.recent.assert_called_once()
        self.app.search.assert_called_once_with(self.spec["title"])
        self.app.preflight.assert_not_called()
        row = offer("One Piece - 064 [1080p]")
        self.process(self.requests.create(dict(self.spec, episode=64), ranked=[row]))
        self.app.preflight.assert_called_once_with(row)
        self.app.find_episode.assert_called_once()
        self.assertTrue(self.app.find_episode.call_args.kwargs["alternatives"])


class TestCatalogPicks(unittest.TestCase):
    """Exercise the real lookup, cache, title filters, and RSS adapter against fixtures."""
    def setUp(self):
        self.app = app = Cuehouse.__new__(Cuehouse)
        app.lock, app.store = threading.RLock(), Store()
        app.pool = ThreadPoolExecutor(max_workers=2)
        self.addCleanup(app.pool.shutdown)
        app.sources = Sources(app.store)
        app.sources.add(dict(kind="rss", name="Test", url="https://feed.invalid/search?q={query}"))
        app.offers, app.search_cache = {}, {}
        app.requests = Mock()
        catalog = Catalog("anime")
        self.series = dict(id=21, title="One Piece", year=1999, aliases=[])
        catalog.searches["series"] = (0, [self.series])
        catalog.search = Mock(return_value=[])
        app.directory = SimpleNamespace(anime_catalog=catalog)
        self.body = dict(title="One Piece", season=1, episode=63, animeId=21, seriesYear=1999)
        self.guide = {"63": dict(seasonNumber=5, episodeNumber=3, absoluteEpisodeNumber=63),
                      "1180": dict(seasonNumber=23, episodeNumber=25, absoluteEpisodeNumber=1180)}

        def read_guide(ident):
            raw = dict(mappings=dict(anilist_id=21), episodes=self.guide)
            return episode_guide._parse(json.dumps(raw).encode(), ident)

        guide = patch("cuehouse.episode_guide.guide", side_effect=read_guide)
        self.lookup = guide.start()
        self.addCleanup(guide.stop)
        self.queries = []
        self.results = {"One Piece": ["One Piece - 1181 [1080p]"]}

        def read(address, limit):
            query = parse_qs(urlsplit(address).query)["q"][0]
            self.queries.append(query)
            return rss([f"<title>{title}</title><link>/fixture.torrent</link>"
                        for title in self.results.get(query, [])])

        reader = patch("sources._read", side_effect=read)
        reader.start()
        self.addCleanup(reader.stop)

    def tearDown(self):
        self.app.requests.create.assert_not_called()

    def test_mapped_episode_below_result_window(self):
        self.results["One Piece 63"] = ["One Piece 1063", "One Piece S01E63", "One Piece 063-077"]
        self.results["One Piece S05E03"] = ["One Piece (2023) S05E03", "One Piece S05E03 [1080p]"]
        row, = self.app.picks(self.body, False)
        self.assertEqual(row["title"], "One Piece S05E03 [1080p]")
        self.assertNotIn("route", row)
        self.assertEqual(self.app.picks(self.body, False), [row])
        self.assertEqual(self.queries, ["One Piece", "One Piece 63", "One Piece S05E03", "One Piece 063"])

    def test_absolute_number_for_later_season(self):
        self.results["One Piece 1180"] = ["[Group] One Piece - 1180 [720p]", "One Piece - 1180.5"]
        row, = self.app.picks(dict(self.body, episode=1180), False)
        self.assertEqual(row["quality"], "720p")
        self.assertEqual(self.queries, ["One Piece", "One Piece 1180", "One Piece S23E25"])

    def test_other_cour_cannot_rewrite_explicit_season(self):
        self.guide["3"] = dict(seasonNumber=5, episodeNumber=3, absoluteEpisodeNumber=63)
        self.results["One Piece"] = ["One Piece - 63", "One Piece S05E03", "One Piece S02E03"]
        row, = self.app.picks(dict(self.body, season=2, episode=3), False)
        self.assertEqual(row["title"], "One Piece S02E03")

    def test_stale_or_invalid_series_identity_stops_before_search(self):
        for fields in (dict(animeId=True), dict(title="The One Piece"), dict(seriesYear=2023)):
            with self.assertRaises(Hold):
                self.app.picks(dict(self.body, **fields), False)
        self.assertFalse(self.queries)
        self.lookup.assert_not_called()
