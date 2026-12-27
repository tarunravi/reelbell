"""Pure offer-selection tests. No network or transfer client."""
from copy import deepcopy
import unittest

from picks import find_releases, rank_releases, season_episode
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
    def test_broadcast_version_absolute_episode(self):
        title = "Winter Night (TV ver.) - 08 (WebDL 1280x720 AAC).mkv"
        rows = [offer(title.replace("08", number), number, 16)
                for number in ("08", "07", "08-12", "08.5", "08 S01E09", "08 batch")]
        result, = rank_releases(rows, "Winter Night", season=1, episode=8, absolute=8)
        self.assertEqual((result["title"], result["quality"]), (title, "720p"))
        self.assertIn("TV version", result["reason"])
        self.assertFalse(rank_releases(rows, "Winter Night", season=1, episode=8))
        self.assertFalse(rank_releases(rows, "Winter Night"))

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

    def test_absolute_mapping_is_precise(self):
        titles = [
            "One Piece S05E03 1080p", "[Team] One Piece - 063v2 [1080p]",
            "One Piece (1999) S05E03 720p", "One Piece - EP0063 1080p",
            "One Piece (2023) S05E03", "One Piece S01E63", "One Piece S05E03.5",
            "One Piece S05E03 (Live Action)", "One Piece - 063 [Remake]",
            "[Live Action] One Piece - 63", "[2023] One Piece S05E03",
            "The One Piece - 063", "One Piece Film Red - 63", "One Piece - 1063",
            "One Piece S02 (063-077) 480p", "One Piece Season 02 (063-077) 480p",
            "[Group] One Piece 054-063 DVDRip", "[Group] One Piece - 982 [0637CBE1].mkv",
            "One Piece - 63-64", "One Piece - 63 [Batch]",
        ]
        result = rank_releases([offer(t, t) for t in titles], "One Piece",
                               season=5, episode=3, absolute=63, year=1999)
        self.assertEqual({r["title"] for r in result}, set(titles[:4]))

    def test_targeted_queries_still_require_exact_match(self):
        searches = []
        def search(query):
            searches.append(query)
            return {
                "One Piece": [offer("One Piece - 1181 [1080p]")],
                "One Piece 63": [offer("One Piece - 1063 [1080p]")],
                "One Piece S05E03": [offer("One Piece S05E03 [720p]")],
                "One Piece 063": [offer("One Piece - 063 [1080p]")],
            }.get(query, [])
        row, = find_releases(search, "One Piece", season=5, episode=3, absolute=63, quality="1080p")
        self.assertEqual(row["quality"], "1080p")
        self.assertEqual(searches, ["One Piece", "One Piece 63", "One Piece S05E03", "One Piece 063"])
        searches.clear()
        self.assertTrue(find_releases(search, "One Piece", season=23, episode=26, absolute=1181))
        self.assertEqual(searches, ["One Piece"])
        searches.clear()
        self.assertFalse(find_releases(search, "One Piece", season=5, episode=4))
        self.assertEqual(searches, ["One Piece", "One Piece S05E04"])

    def test_unseeded_results_keep_searching(self):
        def search(query):
            live = query == "Solstice 2026"
            return [offer("Solstice 2026 1080p", "live" if live else "old", 9 if live else 0)]
        self.assertEqual([r["id"] for r in find_releases(search, "Solstice", year=2026)], ["live", "old"])

    def test_movie_and_alias_search(self):
        def search(query):
            return {"Solstice": [offer("Solstice (2022) 1080p")],
                    "Solstice 2026": [offer("Solstice (2026) 1080p")],
                    "冬の夜": [offer("冬の夜 2x12 [1920x1080].mp4")]}.get(query, [])
        row, = find_releases(search, "Solstice", year=2026)
        self.assertEqual(row["title"], "Solstice (2026) 1080p")
        self.assertTrue(find_releases(search, "Winter Night", season=2, episode=12, aliases=["冬の夜"]))
        self.assertFalse(find_releases(search, "Winter Night", season=2, episode=10, aliases=["冬の夜"]))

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
            with self.assertRaises(Hold):
                find_releases(self.fail, "Solstice", **options)
