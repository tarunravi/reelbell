"""Fixture-only end-to-end tests for title details and long anime guides."""
from concurrent.futures import ThreadPoolExecutor
import io
import json
import os
import socketserver
import tempfile
import threading
import unittest
from unittest.mock import patch

from services import Hold
import stream_client
from test_vpn import Reader, Sample
import vpn_stream

BANNER = "https://s4.anilist.co/file/anilistcdn/media/anime/banner/12-Night.jpg"
PORTRAIT = "https://s4.anilist.co/file/anilistcdn/staff/medium/n7905.png"
TV_PHOTO = "https://static.tvmaze.com/uploads/images/medium_portrait/123/456.jpg"
IMDB = "tt0123456"


def fixture(payload, code=200, mime="application/json"):
    result = Sample(code, mime)
    data = payload if isinstance(payload, bytes) else json.dumps(payload).encode()
    result.length = len(data)
    result.read = io.BytesIO(data).read
    return result


class TitleInfo(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = tmp.name + "/reader"
        self.enterContext(patch.dict(os.environ, CUEHOUSE_VPN_SOCKET=path))
        self.interface = self.enterContext(patch("socket.if_nametoindex", return_value=5))
        self.outbound = self.enterContext(patch("vpn_stream.request"))
        reader = socketserver.UnixStreamServer(path, Reader)
        threading.Thread(target=reader.serve_forever, args=(.02,), daemon=True).start()
        self.addCleanup(reader.server_close)
        self.addCleanup(reader.shutdown)
        self.directory = stream_client.Directory(None)
        self.directory.screen_catalog.searches["night"] = (0, [dict(id=IMDB, format="SERIES")])
        self.directory.anime_catalog.rankings["anime"] = (0, [dict(id=12, format="TV")])

    def test_partial_search_and_details_include_adult_titles(self):
        row = dict(id=81, title=dict(english="Nightfall"), isAdult=True, format="ONA",
                   status="FINISHED", episodes=8, coverImage=dict(large=vpn_stream.COVER_BASE + "night.png"))
        results = dict(data=dict(Page=dict(media=[row])))
        self.outbound.side_effect = [fixture(results), fixture(dict(data=dict(Media=row))), fixture(results)]
        hit, = self.directory.anime("nIGhtfall")
        self.assertEqual((hit["poster"], hit["aired"]), ("/anime-cover/night.png", 8))
        self.assertTrue(hit["adult"])
        self.directory.title_info({"id": 81})
        self.assertNotIn("isAdult:", json.loads(self.outbound.call_args.kwargs["body"])["query"])
        self.assertEqual(vpn_stream.anime("Night"), [hit])

    def test_anime_portraits_and_cache(self):
        actor = dict(name=dict(full="Mika"), image=dict(medium=PORTRAIT))
        edge = dict(node=dict(name=dict(full="Nori")), voiceActors=[actor])
        director = dict(role="Director (eps 1-16)", node=dict(name=dict(full="Luna")))
        row = dict(id=12, isAdult=False, description="<b>After</b>   dawn &amp; dusk.", duration=24,
                   bannerImage=BANNER, staff=dict(edges=[director]),
                   characters=dict(edges=[None, edge, dict(voiceActors=[])]),
                   studios=dict(nodes=[dict(name="Sine")]), countryOfOrigin="JP")
        jpeg = b"\xff\xd8\xffsample"
        self.outbound.side_effect = [fixture(dict(data=dict(Media=row))), fixture(jpeg, mime="image/jpeg"),
                                     fixture(jpeg, mime="image/jpeg")]
        with ThreadPoolExecutor(3) as pool:
            a, b, c = pool.map(self.directory.title_info, [{"id": i} for i in [12, "12", 12]])
        self.assertEqual(a, b)
        self.assertEqual(a, c)
        self.outbound.assert_called_once()
        self.assertEqual(json.loads(self.outbound.call_args.kwargs["body"])["variables"], {"id": 12})
        self.assertEqual(a["synopsis"], "After dawn & dusk.")
        self.assertEqual(a["runtime"], "24 min")
        self.assertEqual(a["directors"], ["Luna"])
        self.assertEqual(a["studios"], ["Sine"])
        self.assertNotIn("https://", json.dumps(a))
        person, = a["cast"]
        self.assertEqual((person["name"], person["role"]), ("Mika", "Nori"))
        for address, expected in ((person["photo"], PORTRAIT), (a["backdrop"], BANNER)):
            self.assertRegex(address, r"^/title-art/[0-9a-f]{32}$")
            self.assertEqual(self.directory.title_art(address.split("/")[-1]), (jpeg, "image/jpeg"))
            self.assertEqual(self.outbound.call_args.args, (expected,))

    def test_series_cast_and_attribution(self):
        match = fixture({}, 301)
        match.headers["Location"] = "https://api.tvmaze.com/shows/89"
        people = [dict(person=dict(name="Alex", image=dict(medium=TV_PHOTO)),
                       character=dict(name="Arden"))]
        self.outbound.side_effect = [fixture(dict(meta=dict(id=IMDB, type="series"))), match, fixture(people)]
        info = self.directory.title_info({"id": IMDB})
        self.assertEqual(info["castCredit"], "TVmaze")
        self.assertEqual(info["cast"][0]["role"], "Arden")
        self.assertTrue(info["cast"][0]["photo"].startswith("/title-art/"))
        self.assertEqual([call.args[0] for call in self.outbound.call_args_list], [
            f"https://v3-cinemeta.strem.io/meta/series/{IMDB}.json",
            f"https://api.tvmaze.com/lookup/shows?imdb={IMDB}",
            "https://api.tvmaze.com/shows/89/cast"])

    def test_optional_cast_outage_uses_names(self):
        bad = fixture({}, 301)
        bad.headers["Location"] = "https://other.invalid/shows/89"
        for failure in (bad, TimeoutError(), fixture({}, 404)):
            self.outbound.side_effect = [fixture(dict(meta=dict(id=IMDB, type="series", cast=["Bee"]))), failure]
            info = vpn_stream.title_info(IMDB, "series")
            self.assertEqual(info["castCredit"], "Cinemeta")
            self.assertEqual(info["cast"], [dict(name="Bee", role="", photo="")])
        self.assertEqual(self.outbound.call_count, 6)

    def test_movie_strip_unknown_metadata(self):
        self.directory.screen_catalog.searches["night"][1][0]["format"] = "MOVIE"
        row = dict(id=IMDB, type="movie", cast=["Maris", "https://other.invalid/", None],
                   director=["Lee"], runtime="98 min", background="https://other.invalid/")
        self.outbound.return_value = fixture(dict(meta=row))
        info = self.directory.title_info({"id": IMDB})
        self.assertNotIn("other.invalid", json.dumps(info))
        self.assertEqual(info["directors"], ["Lee"])
        self.assertTrue(info["backdrop"].startswith("/title-art/"))
        self.assertEqual(len(info["cast"]), 1)
        self.outbound.assert_called_once_with(f"https://v3-cinemeta.strem.io/meta/movie/{IMDB}.json")

    def test_unknown_and_mismatched_metadata(self):
        for ident in (None, False, 0, 83, "12/next", "tt9999999"):
            with self.assertRaises(Hold):
                self.directory.title_info({"id": ident})
        with self.assertRaises(Hold):
            self.directory.title_art("a" * 32)
        for address in (BANNER+"?other", PORTRAIT+"/../x", "https://other.invalid/img"):
            with self.assertRaises(Hold):
                vpn_stream.title_art(address)
        self.outbound.assert_not_called()
        for row in (dict(id=13, isAdult=False), dict(id=12, isAdult="invalid")):
            self.outbound.return_value = fixture(dict(data=dict(Media=row)))
            with self.assertRaises(Hold):
                self.directory.title_info({"id": 12})
        self.outbound.return_value = fixture(dict(meta=dict(id=IMDB, type="movie")))
        with self.assertRaises(Hold):
            self.directory.title_info({"id": IMDB})

    def test_guide_cap_does_not_change_regular_feeds(self):
        limit = 8 * 1024**2
        data = b" " * (2 * 1024**2) + b"{}"
        self.outbound.side_effect = [fixture(data), fixture(data)]
        self.assertEqual(stream_client.read_guide("21", limit), data)
        self.outbound.assert_called_once_with("https://api.ani.zip/mappings?anilist_id=21")
        with self.assertRaises(Hold):
            stream_client.read_feed("https://feed.invalid/", limit)
        self.assertEqual(vpn_stream.FEED_LIMIT, 1024**2)

    def test_only_exact_guide_queries_through_vpn(self):
        limit = vpn_stream.GUIDE_LIMIT
        for ident in (False, -1, "012", "21&a=1", "1234567890", "https://other.invalid/"):
            with self.assertRaises(Hold):
                stream_client.read_guide(ident, limit)
            with self.assertRaises(Hold):
                vpn_stream.guide(ident)
        self.interface.side_effect = OSError
        with self.assertRaises(Hold):
            stream_client.read_guide(21, limit)
        with self.assertRaises(Hold):
            self.directory.title_info({"id": 12})
        self.outbound.assert_not_called()
        self.interface.side_effect = None
        oversized = fixture({})
        oversized.length = limit + 1
        for bad in (oversized, fixture({}, 301), fixture({}, mime="text/html")):
            self.outbound.return_value = bad
            with self.assertRaises(Hold):
                stream_client.read_guide(21, limit)
