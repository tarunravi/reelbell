"""Synthetic Stremio-style index fixtures. The test never contacts the public network."""
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import Mock, patch

from cuehouse import Store
from services import Hold
from streams import Streams, FEED_LIMIT

BASE = "https://index.invalid/base/"
SOURCE = dict(kind="index", url=BASE + "manifest.json", name="North")
SERIES = dict(id="tt0123456", title="The Valley", season=2, episode=7, year=2024)
MOVIE = dict(id="tt0234567", title="The Sea", year=2009)
URL = "https://cdn.invalid/player.mp4?sig=private"
MANIFEST = dict(resources=["stream"], types=["movie", "series"])
RESULT = dict(streams=[dict(url=URL, name="English dub 1080p", title="Untrusted <script>label</script>")])


def data(value):
    return json.dumps(value).encode()


class IndexTests(unittest.TestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.store = Store(Path(root.name))
        self.addCleanup(self.store.db.close)
        self.read = Mock(return_value=data(MANIFEST))
        self.streams = Streams(self.store, self.read)
        self.addCleanup(self.streams.indexes.pool.shutdown)

    def test_provider_checks_only_contact_selected_index(self):
        north = self.streams.add(SOURCE)
        self.streams.add(dict(SOURCE, name="South", url="https://south.invalid/manifest.json"))
        self.read.reset_mock()
        self.read.return_value = data(RESULT)
        rows = self.streams.index_items(dict(SERIES, index=north["id"]))
        self.assertEqual([row["source"] for row in rows], ["North"])
        self.read.assert_called_once()
        self.assertTrue(self.read.call_args.args[0].startswith(BASE))

    def test_languages_before_index_and_video_reads(self):
        from stream_languages import preferences, save
        from stream_choices import StreamChoices
        prefs = preferences(self.store)
        self.assertEqual(prefs, {"sub": "en", "dub": "en"})
        self.streams.add(dict(SOURCE, name="Nika · PT"))
        self.read.reset_mock()
        self.assertEqual(self.streams.index_items(SERIES, prefs), [])
        self.read.assert_not_called()
        self.streams.add(dict(SOURCE, url="https://mixed.invalid/manifest.json"))
        items = [dict(url=BASE + str(i) + ".mp4", name="Legendado") for i in range(8)]
        items.extend([dict(url=BASE + "x.mp4", name="Sub"), dict(url=URL, name="Japanese audio / English sub")])
        self.read.return_value = data(dict(streams=items))
        choices = StreamChoices(self.streams)
        self.addCleanup(choices.pool.shutdown)
        with patch("stream_choices._probe", return_value=dict(ok=True, ms=1)) as probe:
            match, = choices.find(SERIES, prefs)["rows"]
            self.assertEqual(match["language"], "Sub")
            self.assertEqual(self.streams.resolve(match["id"]), URL)
            probe.assert_called_once()
        save(self.store, dict(sub="off", dub="en"))
        self.assertEqual(self.streams.index_items(SERIES, preferences(self.store)), [])
        for value in (dict(sub="off", dub="off"), dict(sub="xx", dub="en"), dict(sub="es")):
            with self.assertRaises(Hold):
                save(self.store, value)

    def test_wrong_language_tries_second_declared_route(self):
        self.read.side_effect = [
            data(dict(resources=["stream"], types=["series", "anime"], idPrefixes=["anilist"])),
            data(dict(streams=[dict(url=URL, name="Portuguese Dub")])), data(RESULT)]
        self.streams.add(SOURCE)
        item, = self.streams.index_items(dict(SERIES, id=654321), dict(sub="off", dub="en"))
        self.assertEqual(item["language"], "Dub")
        self.read.assert_called_with(BASE + "stream/anime/anilist:654321:7.json", FEED_LIMIT)

    def test_only_selected_captions_and_modes(self):
        from stream_languages import select
        tracks = (("a", "eng", "English"), ("b", "spa", "Spanish"))
        prefs = dict(sub="es", dub="en")
        self.assertEqual(select("English dub", tracks, prefs), ("Sub + Dub · ES/EN", tracks[1:]))
        self.assertIsNone(select("English Sub / Portuguese Dub", (), prefs))
        self.assertEqual(select("Dublado", (), dict(sub="off", dub="pt")), ("Dub · PT", ()))

    def test_mp4_same_origin_captions(self):
        self.streams.add(SOURCE)
        track = {"url": "https://cdn.invalid/film.vtt", "lang": "en"}
        self.read.return_value = data({"streams": [{"url": URL, "subtitles": [track]}]})
        item, = self.streams.index_items(MOVIE)
        self.assertEqual(item["captions"][0]["label"], "English")
        self.assertEqual(self.streams.indexes.caption(item["id"], 0), track["url"])

    def test_empty_result_expires_early(self):
        self.streams.add(SOURCE)
        self.read.return_value = data({"streams": []})
        self.assertFalse(self.streams.index_items(MOVIE))
        self.read.return_value = data(RESULT)
        self.assertFalse(self.streams.index_items(MOVIE))
        with self.streams.lock:
            target, = self.streams.indexes.cache
            start, choices = self.streams.indexes.cache[target]
            self.streams.indexes.cache[target] = (start - 9, choices)
        self.assertEqual(len(self.streams.index_items(MOVIE)), 1)

    def test_private_same_origin_captions(self):
        source = self.streams.add(SOURCE)
        url = "https://cdn.invalid/episode.m3u8"
        track = {"url": "https://cdn.invalid/episode.vtt?sig=private", "lang": "eng", "label": "<b>spam</b>"}
        bad = [dict(track, url=v) for v in ("https://localhost/sub.vtt", "https://other.invalid/sub.vtt",
                                           "http://cdn.invalid/file.vtt", "https://cdn.invalid/playlist.m3u8")]
        self.read.return_value = data({"streams": [{"url": url, "subtitles": [
            *bad, track, track, dict(track, lang="x & URL"), dict(track, url="https://cdn.invalid/alt.vtt")]},
            {"url": "https://cdn.invalid/second.m3u8", "name": "Other resolution"}]})
        item, alternate = self.streams.index_items(SERIES)
        self.assertEqual(item["source"], SOURCE["name"])
        self.assertEqual(alternate["source"], SOURCE["name"])
        self.assertEqual(item["captions"], [dict(language="eng", label="English"),
                                            dict(language="eng", label="English · 2")])
        self.assertNotRegex(json.dumps(item), "private|invalid|spam|sig=")
        self.assertEqual(self.streams.indexes.caption(item["id"], 0), track["url"])
        with self.assertRaises(Hold):
            self.streams.indexes.caption(item["id"], -1)
        self.streams.remove(source["id"])
        with self.assertRaises(Hold):
            self.streams.indexes.caption(item["id"], 0)

    def test_imdb_routes_and_private_playback(self):
        source = self.streams.add(SOURCE)
        self.read.assert_called_once_with(SOURCE["url"], FEED_LIMIT)
        self.assertEqual(source["kind"], "index")
        self.read.return_value = data(RESULT)
        item, = self.streams.index_items(SERIES)
        self.read.assert_called_with(BASE + "stream/series/tt0123456:2:7.json", FEED_LIMIT)
        self.assertEqual(item, dict(id=item["id"], title="The Valley", episode="S02E07", year=2024,
                                    language="Dub", quality="1080p", source="North", kind="Stream"))
        self.assertEqual(self.streams.index_items(SERIES), [item])
        self.assertEqual(self.read.call_count, 2)
        movie, = self.streams.index_items(MOVIE)
        self.read.assert_called_with(BASE + "stream/movie/tt0234567.json", FEED_LIMIT)
        self.assertNotEqual(item["id"], movie["id"])
        self.assertEqual(self.streams.items(), [])
        self.assertEqual(self.streams.resolve(item["id"]), URL)
        self.assertNotIn("private", json.dumps(self.store.all("streams")))
        self.assertNotRegex(json.dumps([self.streams.list(), self.streams.current_index_items()]),
                            r"private|invalid|script|https")
        self.streams.remove(source["id"])
        self.assertEqual(self.streams.current_index_items(), [])
        with self.assertRaises(Hold):
            self.streams.resolve(item["id"])

    def test_anilist_only_when_advertised(self):
        source = self.streams.add(SOURCE)
        anime = dict(SERIES, id=654321)
        self.assertEqual(self.streams.index_items(anime), [])
        self.assertEqual(self.streams.index_items(dict(MOVIE, id=654321)), [])
        self.assertEqual(self.streams.index_items(dict(SERIES, id="tt0123456#query")), [])
        self.assertEqual(self.streams.index_items(dict(SERIES, id=None)), [])
        self.assertEqual(self.read.call_count, 1)
        resource = dict(name="stream", types=["series"], idPrefixes=["anilist:"])
        self.read.return_value = data(dict(resources=[resource]))
        self.streams.refresh(source["id"])
        self.assertEqual(self.streams.index_items(SERIES), [])
        self.assertEqual(self.read.call_count, 2)
        self.read.return_value = data(RESULT)
        item, = self.streams.index_items(anime)
        self.read.assert_called_with(BASE + "stream/series/anilist:654321:7.json", FEED_LIMIT)
        self.assertEqual(item["episode"], "S02E07")
        self.read.return_value = data(MANIFEST)
        self.streams.refresh(source["id"])
        self.assertEqual(self.streams.current_index_items(), [])
        with self.assertRaises(Hold):
            self.streams.resolve(item["id"])

    def test_bare_anilist_prefix_and_usable_native_id_skip_alternates(self):
        self.read.return_value = data(dict(resources=["stream"], types=["anime"],
                                           idPrefixes=["anilist", "kitsu"]))
        self.streams.add(SOURCE)
        self.read.return_value = data(RESULT)
        with patch("stream_indexes.episode_guide.guide") as guide:
            item, = self.streams.index_items(dict(SERIES, id=12345))
            guide.assert_not_called()
        self.assertEqual(item["source"], SOURCE["name"])
        self.read.assert_called_with(BASE + "stream/anime/anilist:12345:7.json", FEED_LIMIT)
        self.assertEqual(self.read.call_count, 2)

    def test_setup_notices_and_root_queries_are_not_media(self):
        self.streams.add(SOURCE)
        bad = [dict(url=BASE + "notice.mp4", **{field: text}) for field, text in (
            ("name", "You must sign in to play"), ("title", "Subscription required"),
            ("description", "Setup required"), ("title", "Please configure this addon"))]
        bad.extend([dict(url="https://media.invalid/?id=1", mimeType="video/mp4"),
                    dict(url="https://media.invalid/?id=2", behaviorHints={"notWebReady": False})])
        good = [dict(url=BASE + "sub.mp4", description="Legendado 720p"),
                dict(url=BASE + "dub.m3u8", name="DUBLADO 1080p")]
        self.read.return_value = data(dict(streams=bad + good))
        matches = self.streams.index_items(SERIES)
        self.assertEqual([(item["language"], item["quality"]) for item in matches],
                         [("Sub · PT", "720p"), ("Dub · PT", "1080p")])

    def test_reject_invalid_and_incompatible_manifests(self):
        for url in ("https://127.0.0.1/manifest.json", "http://index.invalid/manifest.json",
                    BASE + "anything.json", BASE + "manifest.json?auth=private"):
            with self.assertRaises(Hold):
                self.streams.add(dict(SOURCE, url=url))
        self.read.assert_not_called()
        for invalid in (b"bad json", b"x" * (FEED_LIMIT + 1), data(dict(resources=["catalog"])),
                        data(dict(MANIFEST, idPrefixes=["other:"])),
                        data(dict(MANIFEST, behaviorHints=dict(configurationRequired=True)))):
            self.read.return_value = invalid
            with self.assertRaises(Hold):
                self.streams.add(SOURCE)
        self.assertEqual(self.streams.list(), [])

    def test_hls_index_accepts_plain_playlist_addresses(self):
        self.streams.add(SOURCE)
        direct = [
            dict(url=BASE + "stream.m3u8"),
            dict(url=BASE + "master.M3U8?sig=private", behaviorHints=dict(notWebReady=True),
                 name="Sub 1080p", mimeType="application/vnd.apple.mpegurl"),
            dict(url=BASE + "playlist.m3u8", behaviorHints=dict(notWebReady=False),
                 contentType="application/x-mpegURL"),
        ]
        self.read.return_value = data(dict(streams=direct + direct))
        rows = self.streams.index_items(SERIES)
        self.assertEqual([self.streams.resolve(r["id"]) for r in rows], [r["url"] for r in direct])
        self.assertEqual((rows[1]["quality"], rows[1]["language"]), ("1080p", "Sub"))
        self.assertNotRegex(json.dumps(rows), "private|invalid|https")

    def test_hls_index_rejects_private_addresses_and_overrides(self):
        self.streams.add(SOURCE)
        url = BASE + "master.m3u8"
        invalid = [
            dict(url=url, behaviorHints=dict(notWebReady="true")),
            dict(url=url, mimeType="text/html"), dict(url=url, mimeType="video/mp4"),
            dict(url="https://127.0.0.1/live.m3u8"), dict(url="http://media.invalid/live.m3u8"),
            dict(url=BASE + "live%2em3u8"), dict(url=BASE + "movie?file=master.m3u8"),
            dict(url=url, behaviorHints=[]), dict(url=URL, behaviorHints=dict(notWebReady=True)),
        ]
        for field in ("headers", "request_headers", "cookies", "drm", "DRMConfig", "proxy",
                      "proxyHeaders", "referer", "licenseUrl", "User-Agent", "keySystem"):
            invalid.append(dict(url=url, **{field: "private"}))
            invalid.append(dict(url=url, behaviorHints={"notWebReady": True, field: "private"}))
        self.read.return_value = data(dict(streams=invalid))
        self.assertEqual(self.streams.index_items(SERIES), [])

    def test_relay_only_mp4_requires_matching_format_and_no_headers(self):
        self.streams.add(SOURCE)
        hints = dict(notWebReady=True, filename="Show.mp4")
        self.read.return_value = data(dict(streams=[
            dict(url=BASE + "wrong.mp4", behaviorHints=dict(hints, filename="clip.mkv")),
            dict(url=BASE + "other", behaviorHints=hints),
            dict(url=BASE + "header.mp4", behaviorHints=dict(hints, proxyHeaders={})),
            dict(url=BASE + "fake.mp4", behaviorHints=hints, mimeType="text/html"),
            dict(url=URL, name="360p", behaviorHints=hints)]))
        row, = self.streams.index_items(SERIES)
        self.assertEqual(self.streams.resolve(row["id"]), URL)
        self.assertNotIn("filename", row)
        self.assertEqual(row["quality"], "360p")

    def test_ignore_non_media_and_special_requests(self):
        self.streams.add(SOURCE)
        invalid = [dict(url=BASE + name, behaviorHints=dict(notWebReady=False)) for name in
                   ["episode.torrent", "playlist.m3u", "manifest.mpd", "embed/vid", "index.html",
                    "watch?name=video.mp4", "movie.mkv", "stream/playlist", "page/12"]]
        invalid.extend([dict(url=URL, **{field: "private"}) for field in
                        ("externalUrl", "infoHash", "headers", "ytId", "proxyHeaders", "sources")])
        invalid.extend([dict(url="http://public.invalid/film.mp4"), dict(url="https://127.0.0.1/movie.mp4"),
                        dict(url=URL, behaviorHints=dict(proxyHeaders={"request": {"Cookie": "private"}})),
                        dict(url=URL, behaviorHints=dict(notWebReady=True)), dict(url=URL, mimeType="text/html")])
        direct = dict(url=BASE + "video/17", behaviorHints=dict(notWebReady=False), title="Sub 720p")
        self.read.return_value = data(dict(streams=invalid + [direct, direct]))
        item, = self.streams.index_items(SERIES)
        self.assertEqual(self.streams.resolve(item["id"]), direct["url"])
        self.assertEqual((item["language"], item["quality"]), ("Sub", "720p"))

    def test_refresh_and_expiry(self):
        self.streams.add(SOURCE)
        self.read.return_value = data(RESULT)
        with patch("stream_indexes.time") as timer:
            timer.monotonic.return_value = 100
            first, = self.streams.index_items(SERIES)
            self.assertEqual(self.streams.index_items(dict(SERIES, refresh=True)), [first])
            self.assertEqual(self.read.call_count, 2)
            timer.monotonic.return_value = 120
            self.read.return_value = data(dict(streams=[dict(url=BASE + "other.mp4")]))
            second, = self.streams.index_items(dict(SERIES, refresh=True))
            self.assertNotEqual(first["id"], second["id"])
            with self.assertRaises(Hold):
                self.streams.resolve(first["id"])
            timer.monotonic.return_value = 740
            self.assertEqual(self.streams.current_index_items(), [])
            with self.assertRaises(Hold):
                self.streams.resolve(second["id"])

    def test_offline_results_are_throttled_and_redacted(self):
        self.streams.add(SOURCE)
        self.read.side_effect = TimeoutError(URL)
        for _ in range(2):
            with self.assertRaises(Hold) as failure:
                self.streams.index_items(MOVIE)
            self.assertNotIn("private", str(failure.exception))
        self.assertEqual(self.read.call_count, 2)

    def test_fast_sources_survive_offline_index_and_share_results(self):
        for label in ("First", "Down", "Last"):
            self.streams.add(dict(SOURCE, name=label, url=BASE + label + "/manifest.json"))

        def fixture(target, limit):
            name = target.removeprefix(BASE).split("/")[0]
            if name == "Down":
                raise TimeoutError(URL)
            return data(dict(streams=[dict(url=BASE + name + str(i) + ".mp4") for i in range(12)]))

        self.read.side_effect = fixture
        rows = self.streams.index_items(MOVIE)
        self.assertEqual([r["source"] for r in rows], ["First", "Last"] * 8)
        self.assertEqual(rows, self.streams.index_items(MOVIE))
        self.assertEqual(self.read.call_count, 6)

    def test_same_episode_shares_inflight_read_and_new_episode_is_independent(self):
        self.streams.add(SOURCE)
        started, finish = threading.Event(), threading.Event()

        def fixture(endpoint, limit):
            if endpoint.endswith(":2:7.json"):
                started.set()
                finish.wait(4)
            return data(RESULT)

        self.read.side_effect = fixture
        with ThreadPoolExecutor(max_workers=2) as pool:
            try:
                first = pool.submit(self.streams.index_items, SERIES)
                self.assertTrue(started.wait(2))
                second = pool.submit(self.streams.index_items, SERIES)
                other, = self.streams.index_items(dict(SERIES, episode=8))
                self.assertEqual(other["episode"], "S02E08")
            finally:
                finish.set()
            self.assertEqual(first.result(), second.result())
        self.assertEqual(self.read.call_count, 3)

    def test_timeout_followed_by_removal_never_republishes(self):
        source = self.streams.add(SOURCE)
        finish = threading.Event()
        self.addCleanup(finish.set)

        def delayed(*args):
            finish.wait(5)
            return data(RESULT)

        self.read.side_effect = delayed
        with patch("stream_indexes.WAIT_SECONDS", .01):
            with self.assertRaises(Hold):
                self.streams.index_items(SERIES)
        self.streams.remove(source["id"])
        finish.set()
        self.streams.indexes.pool.shutdown()
        self.assertEqual(self.streams.indexes.cache, {})
        self.assertEqual(self.streams.current_index_items(), [])
