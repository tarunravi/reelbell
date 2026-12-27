import io
import unittest
from contextlib import contextmanager
from unittest.mock import patch

import audiobooks as books
from services import Hold


class SpokenWordTests(unittest.TestCase):
    def setUp(self):
        books.details.cache_clear()
        books.audio.cache_clear()
        self.addCleanup(books.details.cache_clear)
        self.addCleanup(books.audio.cache_clear)
        self.data = dict(metadata=dict(identifier="novel", collection="librivoxaudio",
                                       mediatype="audio", title="Novel"),
                         dir="/12/items/novel", d1="ia800001.us.archive.org",
                         files=[dict(name=name, size=size) for name, size in
                                [("part10.mp3", 8), ("part2.mp3", 6), ("part2_64kb.mp3", 4),
                                 ("../track.mp3", 2), ("cover.png", 4)]])
        mock = patch.object(books, "read", return_value=self.data)
        self.read = mock.start()
        self.addCleanup(mock.stop)

    def test_directory_and_chapters(self):
        book, links = books.details("novel")
        self.assertEqual([c["size"] for c in book["chapters"]], [4, 8])
        chapter = book["chapters"][0]["id"]
        self.assertTrue(links[chapter][0].endswith("/part2_64kb.mp3"))
        with self.assertRaises(Hold):
            books.audio("novel", "unknown")

        @contextmanager
        def channel(operation, url):
            self.assertEqual(operation, "segment")
            self.assertEqual(url, links[chapter][0])
            yield {"size": 4}, io.BytesIO(b"ID3a")

        with patch.object(books.stream_client, "channel", channel):
            self.assertEqual(books.audio("novel", chapter), b"ID3a")

    def test_reject_invalid_sources(self):
        with self.assertRaises(Hold):
            books.details("../novel")
        with self.assertRaises(Hold):
            books.search("novel", "unlisted")
        self.read.assert_not_called()
        self.data["d1"] = "ia800001.us.archive.org.example.com"
        with self.assertRaises(Hold):
            books.details("novel")
        self.data["metadata"]["mediatype"] = "movies"
        with self.assertRaises(Hold):
            books.details("novel")

    def test_index_queries(self):
        self.read.return_value = {"response": {"docs": [self.data["metadata"]]}}
        for index, collection in books.INDEXES.items():
            self.assertEqual(books.search("Novel", index)[0]["id"], "novel")
            self.assertIn(collection, self.read.call_args.args[0])

    @patch.dict("spoken_catalog.SITES", {"fiction":"books.invalid","other":"other.invalid"}, clear=True)
    @patch.dict("spoken_catalog.MEDIA", {"fiction":["audio.invalid"]}, clear=True)
    @patch("spoken_catalog.page")
    def test_paginated_spoken_recording(self, page):
        host = "https://books.invalid/novel/"
        title = "Jane Smith &#8211; Novel Audiobook"
        page.return_value = f'<h2 class="entry-title"><a href="{host}">{title}</a></h2>'
        row, = books.search("Novel", "fiction")
        self.assertEqual(row["author"], "Jane Smith")
        pre = '<source type="audio/mpeg" src="https://audio.invalid/wp-content/uploads/'
        page.side_effect = [f'<h1>{title}</h1><a href="{host}2/">{pre}01.mp3?_=1">',
                            pre+'02.mp3">']
        book, links = books.details(row["id"])
        self.assertEqual(book["title"], "Novel")
        self.assertEqual(len(links), 2)
        self.assertEqual(page.call_args.args[0], host+"2/")
        with self.assertRaises(Hold):
            books.details("fiction:../novel")

    @patch.dict("spoken_catalog.SITES", {"fiction":"books.invalid","other":"other.invalid"}, clear=True)
    @patch.dict("spoken_catalog.MEDIA", {"fiction":["audio.invalid"]}, clear=True)
    @patch("spoken_catalog.search")
    def test_combined_catalog_keeps_editions_and_survives_outage(self, search):
        self.read.return_value = {"response": {"docs": [self.data["metadata"]]}}
        def lookup(query, index):
            if index == "other":
                raise Hold("offline")
            return [dict(id="fiction:novel", title="Novel", author="Author")]
        search.side_effect = lookup
        rows = books.search("Novel", "all")
        self.assertEqual([r["id"] for r in rows], ["fiction:novel", "novel"])

    @patch("audiobooks.stream_client.read_feed")
    def test_cover_matches_author_and_artwork_host(self, read):
        import json
        art = "https://is1-ssl.mzstatic.com/image/thumb/Books/example/100x100bb.jpg"
        read.side_effect = [json.dumps({"results": [
            dict(collectionName="Novel", artistName="Other", artworkUrl100=art),
            dict(collectionName="Novel", artistName="Author", artworkUrl100="https://example.org/image.jpg"),
            dict(collectionName="Novel (Unabridged)", artistName="Author", artworkUrl100=art)
        ]}), b"\xff\xd8image"]
        books.jacket.cache_clear()
        self.addCleanup(books.jacket.cache_clear)
        self.assertEqual(books.jacket("Novel", "Author"), b"\xff\xd8image")
        self.assertEqual(read.call_args.args[0], art.replace("100x100", "600x600"))
