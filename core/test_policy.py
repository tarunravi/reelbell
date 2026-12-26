"""Fixture checks. Run from app with python3 -B -m unittest core.test_policy."""
from concurrent.futures import ThreadPoolExecutor
import itertools
import unittest
from unittest.mock import patch

import core


class Policy(unittest.TestCase):
    def test_server_baseline(self):
        rows = [dict(id=str(i), source=name, ms=ms, ok=ms is not None)
                for i, (name, ms) in enumerate(itertools.product(["Z", "a", "A"], [100, None, 8]))]
        expected = sorted(rows, key=lambda r: (not r["ok"], r["ms"] or 0, r["source"].casefold()))
        self.assertEqual(core.order_sources(iter(rows)), expected)
        self.assertIs(core.next_source(rows), expected[0])
        self.assertIsNone(core.next_source([]))

    def test_preferences_and_failover(self):
        rows = [
            dict(id="a", source="Local", ok=True, local=True, language="Dub"),
            dict(id="b", source="A", ok=True, language="Sub", quality="720p", ms=2),
            dict(id="c", source="B", ok=True, language="Sub", quality="1080p", ms=90),
            dict(id="d", source="C", ok=False, language="Sub", quality="1080p"),
        ]
        self.assertIs(core.next_source(rows), rows[0])
        self.assertIs(core.next_source(rows, "sub"), rows[1])
        self.assertIs(core.next_source(rows, "sub", "1080p"), rows[2])
        self.assertIs(core.next_source(rows, "sub", "1080p", {"c"}), rows[1])
        self.assertIsNone(core.next_source(rows, failed={"a", "b", "c"}))

    def test_releases_against_baseline(self):
        quality = ("1080p", "720p", "2160p", "Unknown", "480p")
        rows = [dict(id=str(i), title=codec, quality=q, seeds=n)
                for i, (q, codec, n) in enumerate(itertools.product(
                    quality, ["H.264", "X264", "AVC", "HEVC"], [0, 9, 2**31-1]))]
        expected = sorted(rows, key=lambda r: (min(3, quality.index(r["quality"])),
                                               r["title"] == "HEVC", -r["seeds"], r["id"]))
        self.assertEqual(core.release_order(reversed(rows)), expected)

    def test_progress(self):
        for position in (float("inf"), float("nan"), -1, 11):
            with self.assertRaises(ValueError):
                core.progress(position, 10)
            self.assertEqual(core.resume(position, 10), 0)
        self.assertEqual(core.resume(**core.progress(8.75, 10, True)), 8.75)
        self.assertEqual(core.resume(**core.progress(9, 10, True)), 0)
        self.assertEqual(core.resume(**core.progress(9, 10)), 9)

    def test_workers(self):
        with ThreadPoolExecutor(4) as pool:
            self.assertEqual(list(pool.map(lambda p: core.resume(p, 100), range(100))), list(range(100)))


class Fallback(Policy):
    def setUp(self):
        self.enterContext(patch.object(core, "_lib", None))
        self.assertFalse(core.active())
