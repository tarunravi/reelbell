"""Pure offer-selection tests. No network or transfer client."""
from copy import deepcopy
import unittest

from picks import rank_releases, season_episode
from services import Hold


EPISODES = [
    "[Group-A] Winter Night 2nd Season - 12 [1080p CR WEB-DL AVC AAC][MultiSub][1234ABCD]",
    "[Group-B] - Winter Night - S02E12 [1080p Source WEB-DL]",
    "Winter Night S02E12 1080p AMZN WEB-DL DDP 2.0 H.264 | Winter Night 2nd Season",
    "Winter.Night.Season.2.Episode.12.720p.Dual.Audio.HEVC.mkv",
    "冬の夜 2x12 [1920x1080].mp4",
]


def offer(title, ident="one", seeds=4):
    return dict(id=ident, title=title, route="https://fixture.invalid/file", seeds=seeds,
                size=1000, source="Test feed " + ident)


class TestPicks(unittest.TestCase):
    def test_multiple_title_conventions(self):
        rows = [offer(title, str(i), i) for i, title in enumerate(EPISODES)]
        for row in rows:
            with self.subTest(name=row["title"]):
                self.assertEqual(season_episode(row["title"]), (2, 12))
        result = rank_releases(rows, "Winter Night 2nd Season", season="2", episode="12",
                               aliases=["Winter Night", "冬の夜"])
        self.assertEqual([r["id"] for r in result], ["2", "0", "4", "1", "3"])
        self.assertEqual(result[2]["quality"], "1080p")
        self.assertIn("S02E12", result[0]["reason"])
        self.assertIn("2 seeders", result[0]["reason"])

    def test_exact_identity_excludes_similar_titles_and_packs(self):
        suffixes = [
            "S01E12", "S02E13", "S02", "2nd Season", "3rd Season - 12", "S02E12E13", "S02E12-13",
            "S02E12 to 13", "S02E12-S02E13", "S02E12.5", "S02E12 Sample", "S02E12 720p",
            "S02E12.zip", "S02E12 Season Pack", "Movie", "Movie S02E12", "Aftermath S02E12",
            "S02E12 1080p | Winter Night 3rd Season", "S02E12 [Batch]", "S02E12 [Complete]",
            "S02E12 OVA", "12", "E12", "Season 2 Episode 12-14",
        ]
        for suffix in suffixes:
            title = "Winter Night " + suffix + " 1080p"
            with self.subTest(title=title):
                self.assertFalse(rank_releases([offer(title)], "Winter Night", season=2, episode=12))
        self.assertIsNone(season_episode("Winter Night S02E12-13"))
        self.assertIsNone(season_episode("Winter Night - 12"))

    def test_absolute_numbering_is_opt_in(self):
        rows = [offer(f"[Group] Winter Night - {s} [1080p]", s) for s in
                ("182v2", "Ep 182", "182-183", "182+183", "182.5", "12", "S01E182", "S02E12")]
        result = rank_releases(rows, "Winter Night", season=2, episode=12, absolute=182)
        self.assertEqual({r["id"] for r in result}, {"182v2", "Ep 182", "S02E12"})
        result = rank_releases(rows, "Winter Night", absolute=182)
        self.assertEqual({r["id"] for r in result}, {"182v2", "Ep 182"})

    def test_movie_year_and_sequels(self):
        rows = [offer(f"Polar Day {suffix} 1080p", suffix) for suffix in
                ("2020", "1998", "", "Two 2020", "S01E01", "2020 S01E01", "2020 Trailer")]
        self.assertFalse(rank_releases(rows, "Polar Day"))
        result = rank_releases(rows, "Polar Day", year=2020)
        self.assertEqual([r["id"] for r in result], ["2020"])
        self.assertEqual(rank_releases([offer("2001.1968.1080p")], "2001", year=1968)[0]["quality"], "1080p")

    def test_order_duplicate_and_source_eligibility(self):
        rows = [offer("Solstice 2025 " + q, key, seeds) for key, q, seeds in (
            ("one", "720p", 7), ("two", "1080p", 3), ("three", "1080p", 8), ("four", "4K", 9))]
        rows.extend([dict(rows[0], route="", id="blocked"), dict(rows[1])])
        before = deepcopy(rows)
        result = rank_releases(rows, "Solstice", year=2025)
        self.assertEqual([r["id"] for r in result], ["three", "two", "one", "four"])
        self.assertEqual(rows, before)
        self.assertEqual(result[0]["route"], rows[2]["route"])

    def test_invalid_selectors(self):
        for options in ({"episode": 2}, {"season": 1}, {"absolute": 0}, {"aliases": "x"},
                        {"season": 1, "episode": False}, {"year": 3}):
            with self.assertRaises(Hold):
                rank_releases([], "Solstice", **options)
