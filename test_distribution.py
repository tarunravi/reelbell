"""Keep deployment data outside the application release."""
import json
from pathlib import Path
import tempfile
import unittest

import spoken_catalog


class DistributionTests(unittest.TestCase):
    def test_private_catalog_configuration(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "book-catalogs.json"
            self.assertEqual(spoken_catalog.load_catalogs(path), ({}, {}))
            for host in ["user@books.invalid", "books.invalid/path", "https://books.invalid", "127.0.0.1"]:
                path.write_text(json.dumps({"fiction": {"host": host, "media": ["media.invalid"]}}))
                with self.assertRaises(ValueError):
                    spoken_catalog.load_catalogs(path)
            path.write_text(json.dumps({"fiction": {"host": "books.invalid", "media": ["media.invalid"]}}))
            self.assertEqual(spoken_catalog.load_catalogs(path),
                             ({"fiction": "books.invalid"}, {"fiction": ["media.invalid"]}))

    def test_no_bundled_directory(self):
        root = Path(__file__).parent / "static"
        self.assertFalse((root / "watch-sites.js").exists())
        self.assertNotIn("watch-sites.js", (root / "index.html").read_text())
