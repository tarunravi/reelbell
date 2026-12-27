"""Offline anime film ID and declared movie-route checks."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch
from urllib.parse import parse_qs, urlsplit

import episode_guide
from cuehouse import Store
from streams import Streams


MOVIE = dict(id=177778, year=2025, title="Batman Ninja vs. Yakuza League")
IMDB = "tt32508210"
META = dict(type="movie", id=IMDB, moviedb_id=1297763)
BASE = "https://films.invalid/"


def payload(**fields):
    return json.dumps(fields).encode()


def movie(**fields):
    ids = dict(anilist_id=177778, type="MOVIE", imdb_id=None, kitsu_id=48924, themoviedb_id="1297763")
    ids.update(fields)
    return payload(mappings=ids)


def linked(*ids):
    return payload(results=dict(bindings=[dict(imdb=dict(type="literal", value=i)) for i in ids]))


class FilmLookups(unittest.TestCase):
    def setUp(self):
        episode_guide._cache.clear()
        self.addCleanup(episode_guide._cache.clear)
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        store = Store(Path(root.name))
        self.addCleanup(store.db.close)
        self.read = Mock()
        self.sources = Streams(store, self.read)
        self.addCleanup(self.sources.indexes.pool.shutdown)
        self.guide = self.enterContext(patch("stream_client.read_guide", return_value=movie()))
        self.metadata = self.enterContext(patch("stream_client.read_feed"))

    def index(self, prefixes, types=("movie",)):
        self.read.return_value = payload(resources=["stream"], types=types, idPrefixes=prefixes)
        self.sources.add(dict(name="Films", kind="index", url=BASE + "manifest.json"))
        self.read.reset_mock()
        self.read.return_value = payload(streams=[dict(url="https://cdn.invalid/v.mp4")])

    def test_batman_film_verified_against_two_numeric_catalog_ids(self):
        self.index(["tt"])
        self.metadata.side_effect = [linked(IMDB), payload(meta=META)]
        row, = self.sources.index_items(MOVIE)
        self.assertEqual(row["episode"], "")
        self.assertEqual(row["year"], 2025)
        self.assertEqual(row["title"], MOVIE["title"])
        self.assertEqual(self.read.call_args.args[0], BASE + "stream/movie/" + IMDB + ".json")
        lookup, lookup_meta = self.metadata.call_args_list
        parsed = urlsplit(lookup.args[0])
        self.assertEqual(parsed.hostname, "query.wikidata.org")
        query, = parse_qs(parsed.query)["query"]
        self.assertIn('wdt:P4947 "1297763"', query)
        self.assertNotIn(MOVIE["title"], query)
        self.assertEqual(lookup_meta.args[0], "https://v3-cinemeta.strem.io/meta/movie/" + IMDB + ".json")
        self.assertEqual(self.sources.index_items(dict(MOVIE, id="177778")), [row])
        self.assertEqual(self.metadata.call_count, 2)
        self.guide.assert_called_once()
        self.read.assert_called_once()

    def test_declared_movie_prefixes_preserve_ids_without_an_episode_suffix(self):
        self.index(["anilist:", "kitsu", "tmdb:", "tt"])
        self.guide.return_value = movie(imdb_id=IMDB)
        self.read.side_effect = [payload(streams=[])] * 3 + [self.read.return_value]
        self.assertEqual(len(self.sources.index_items(MOVIE)), 1)
        self.assertEqual([c.args[0] for c in self.read.call_args_list], [
            BASE + "stream/movie/" + ident + ".json" for ident in
            ("anilist:177778", IMDB, "kitsu:48924", "tmdb:1297763")])
        self.metadata.assert_not_called()

    def test_direct_anilist_does_not_wait_for_guide_if_already_available(self):
        self.index(["anilist", "tt"])
        self.assertEqual(len(self.sources.index_items(MOVIE)), 1)
        self.guide.assert_not_called()
        self.metadata.assert_not_called()
        self.assertEqual(self.read.call_args.args[0], BASE + "stream/movie/anilist:177778.json")

    def test_no_title_fallback_or_caller_id_override(self):
        self.index(["tt"])
        for fields in (dict(anilist_id=21), dict(themoviedb_id=None), dict(themoviedb_id=True),
                       dict(themoviedb_id="123?bad"), dict(type="OVA"), dict(imdb_id="tt32508210/other")):
            episode_guide._cache.clear()
            self.guide.return_value = movie(**fields)
            self.assertEqual(self.sources.index_items(dict(MOVIE, imdb=IMDB)), [])
        self.metadata.assert_not_called()
        self.read.assert_not_called()

    def test_provider_must_confirm_the_same_movie(self):
        self.index(["tt"])
        for result in [linked(), linked(IMDB, "tt7123456"), linked("tt32508210?q=1"), b"x" * 16385]:
            episode_guide._cache.clear()
            self.metadata.reset_mock()
            self.metadata.return_value = result
            self.assertEqual(self.sources.index_items(MOVIE), [])
            self.metadata.assert_called_once()
        for fields in (dict(type="series"), dict(moviedb_id=25), dict(id="tt7123456"), dict(genres="invalid")):
            episode_guide._cache.clear()
            self.metadata.side_effect = [linked(IMDB), payload(meta=dict(META, **fields))]
            self.assertEqual(self.sources.index_items(MOVIE), [])
        self.read.assert_not_called()

    def test_failed_optional_lookup_preserves_a_direct_kitsu_movie(self):
        self.index(["tt", "kitsu:"])
        self.metadata.side_effect = TimeoutError("upstream")
        self.assertEqual(len(self.sources.index_items(MOVIE)), 1)
        self.assertEqual(self.read.call_args.args[0], BASE + "stream/movie/kitsu:48924.json")

    def test_anime_series_namespace_is_not_a_film_route(self):
        self.index(["kitsu:", "anilist:", "tt"], types=["anime", "series"])
        self.assertEqual(self.sources.index_items(MOVIE), [])
        self.guide.assert_not_called()
        self.read.assert_not_called()

    def test_movie_synthetic_episode_cannot_trigger_an_imdb_series_lookup(self):
        self.index(["tt"], types=["movie", "series"])
        self.guide.return_value = payload(
            mappings=dict(anilist_id=177778, type="MOVIE", imdb_id=IMDB),
            episodes={"1": dict(seasonNumber=1, episodeNumber=1, absoluteEpisodeNumber=1)})
        self.assertEqual(self.sources.index_items(dict(MOVIE, season=1, episode=1)), [])
        self.read.assert_not_called()
