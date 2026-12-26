"""No live providers. Discovery fixtures cover both anime numbering schemes and file delivery."""
from concurrent.futures import ThreadPoolExecutor
import json
import unittest
from unittest.mock import patch, call

from services import Hold
import subtitles

BASE = subtitles.BASE
LIMIT = subtitles.LIMIT
ANIME = dict(id=21, season=1, episode=63)
MOVIE = dict(id="tt1234567")
GUIDE = dict(imdb="tt0388629", episodes={"63": dict(episode=3, season=5, absolute=63)})
VTT = (b"WEBVTT\r\n\r\n"
       b"1\r\n00:00:00.100 --> 00:00:01.200\r\n<i>First</i>\r\n\r\n"
       b"2\r\n00:00:01.300 --> 00:00:02.400\r\nTwo &amp; three\r\n\r\n"
       b"3\r\n01:02:01.500 --> 01:02:03.750\r\nLast\r\n")


def file(n, **fields):
    return dict(url=f"{BASE}/s/{n}.vtt", lang="eng") | fields


def listing(*rows):
    return json.dumps(dict(subtitles=list(rows))).encode()


def token(row):
    return row["url"].split("/")[-1].removesuffix(".vtt")


class TestSubtitles(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(subtitles, "_cache", {}))
        self.guide = self.enterContext(patch("episode_guide.guide", return_value=GUIDE))
        self.read = self.enterContext(patch("stream_client.read_feed"))

    def test_long_running_show_uses_verified_absolute_on_miss(self):
        self.read.side_effect = [listing(), listing(file(10), file(11)), VTT, VTT.replace(b"Last", b"Next")]
        rows = subtitles.discover(ANIME)
        self.assertEqual(self.read.call_args_list, [
            call(f"{BASE}/subtitles/series/tt0388629:5:3.json", LIMIT),
            call(f"{BASE}/subtitles/series/tt0388629:1:63.json", LIMIT),
            call(f"{BASE}/s/10.vtt", LIMIT), call(f"{BASE}/s/11.vtt", LIMIT)])
        self.assertEqual([r["label"] for r in rows], ["English", "English · 2"])
        self.assertEqual(rows[0]["end"], 3723.75)
        self.assertNotIn("https", json.dumps(rows))
        self.assertRegex(rows[0]["url"], r"^/subtitle/[0-9a-f]{32}\.vtt$")
        data = subtitles.track(token(rows[0]))
        self.assertTrue(data.startswith(b"WEBVTT\n\n"))
        self.assertIn(b"First", data)
        self.assertIn(b"Two &amp; three", data)
        self.assertNotIn(b"<i>", data)
        self.assertIn(b"Next", subtitles.track(token(rows[1])))
        self.assertEqual(rows, subtitles.discover(dict(ANIME, id="21")))
        self.assertEqual(self.read.call_count, 4)

    def test_disagreement_or_no_verifiable_id_never_causes_a_guess(self):
        self.assertEqual(subtitles.discover(dict(ANIME, season=2)), [])
        self.assertEqual(subtitles.discover(dict(ANIME, episode=64)), [])
        self.assertEqual(subtitles.discover(dict(id=21)), [])
        self.guide.return_value = dict(GUIDE, imdb=None)
        self.assertEqual(subtitles.discover(ANIME), [])
        self.read.assert_not_called()

    def test_cour_and_anime_film(self):
        self.guide.return_value = dict(imdb="tt1234567", episodes={"8": dict(season=2, episode=8, absolute=178)})
        self.read.side_effect = [listing(file(1)), VTT, listing(file(2)), VTT]
        self.assertEqual(len(subtitles.discover(dict(id=225, season=2, episode=8))), 1)
        self.assertEqual(self.read.call_args_list[0], call(f"{BASE}/subtitles/series/tt1234567:2:8.json", LIMIT))
        self.guide.return_value = dict(imdb="tt1234567", movie=True, episodes={})
        self.assertEqual(len(subtitles.discover(dict(id=226))), 1)
        self.assertEqual(self.read.call_args_list[2], call(f"{BASE}/subtitles/movie/tt1234567.json", LIMIT))
        self.assertEqual(subtitles.discover(dict(id=226, season=1, episode=1)), [])
        self.assertEqual(self.read.call_count, 4)

    def test_external_urls_and_headers_cannot_be_requested(self):
        bad = [f"{BASE}/s/10.vtt?secret=x", f"{BASE}/s/../7.vtt", f"{BASE}/s/3.m3u8",
               "https://127.0.0.1/s/10.vtt", "https://unrelated.invalid/s/10.vtt", False]
        self.read.side_effect = [listing(*[file(1, url=u) for u in bad], file(1, lang="spa"),
                                         file(2, proxyHeaders={}), file(3, headers={"x":"y"}), file(4)), VTT]
        row, = subtitles.discover(dict(id="tt1234567", season=1, episode=2))
        self.assertEqual(row["language"], "en")
        self.assertEqual(self.read.call_args_list, [
            call(f"{BASE}/subtitles/series/tt1234567:1:2.json", LIMIT), call(f"{BASE}/s/4.vtt", LIMIT)])
        self.guide.assert_not_called()

    def test_invalid_selection_uses_no_network(self):
        for body in [dict(id=True), dict(id="tt1234567/123"), dict(id=0), dict(id="001"), dict(id=1.0),
                     dict(MOVIE, url="https://unrelated.invalid"), dict(ANIME, episode="0"),
                     dict(ANIME, season=True), dict(MOVIE, season=1), dict(MOVIE, episode=1)]:
            with self.assertRaises(Hold):
                subtitles.discover(body)
        self.read.assert_not_called()
        self.guide.assert_not_called()

    def test_bad_text_does_not_create_tracks(self):
        for raw in [b"", b"WEBVTT\n\n00:00:03.222 --> 00:00:04.123\nService notice\n",
                    VTT.replace(b"WEBVTT", b"HTML"), VTT + b"\x00", VTT + b"\xff",
                    VTT.replace(b" --> ", b" --> +"), VTT * 4000]:
            with self.assertRaises((Hold, ValueError)):
                subtitles._webvtt(raw)
        self.read.side_effect = [listing(file(1), file(2), file(3)), Hold("private"), b"<html>", b"WEBVTT"]
        self.assertEqual(subtitles.discover(MOVIE), [])
        self.assertEqual(subtitles.discover(MOVIE), [])
        self.assertEqual(self.read.call_count, 4)

    def test_opaque_tracks_expire_without_network_and_duplicates_collapse(self):
        self.read.side_effect = [listing(file(1), file(1), file(2)), VTT, VTT]
        with patch.object(subtitles, "time") as clock:
            clock.monotonic.return_value = 5
            with ThreadPoolExecutor(3) as pool:
                a, b, c = pool.map(subtitles.discover, [MOVIE] * 3)
            self.assertEqual(a, b)
            self.assertEqual(b, c)
            row, = a
            self.assertTrue(subtitles.track(token(row)))
            clock.monotonic.return_value = 8000
            with self.assertRaises(Hold):
                subtitles.track(token(row))
            with self.assertRaises(Hold):
                subtitles.track("invalid")
        self.assertEqual(self.read.call_count, 3)
