"""Control and media path tests without any external connections."""
from contextlib import contextmanager
from email.message import Message
import io
import ipaddress
import json
import os
from pathlib import Path
import socket
import socketserver
import tempfile
import threading
import unittest
from unittest.mock import patch

from cuehouse import Store
import stream_client
import vpn_stream
from services import Hold


class Reader(socketserver.BaseRequestHandler):
    def handle(self):
        vpn_stream.serve(self.request)


class Sample(io.BytesIO):
    def __init__(self, status=206, mime="video/mp4", span="bytes 0-3/8"):
        super().__init__(b"test")
        self.status = status
        self.length = 4
        self.headers = Message()
        self.headers["Content-Type"] = mime
        self.headers["Content-Range"] = span
        self.getheader = self.headers.get


class TestVPN(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = str(Path(tmp.name, "stream.sock"))
        self.enter_patch(patch.dict(os.environ, CUEHOUSE_VPN_SOCKET=self.path))
        self.enter_patch(patch("socket.if_nametoindex", return_value=5))
        reader = socketserver.UnixStreamServer(self.path, Reader)
        threading.Thread(target=reader.serve_forever, args=(.02,), daemon=True).start()
        self.addCleanup(reader.server_close)
        self.addCleanup(reader.shutdown)

    def enter_patch(self, context):
        result = context.start()
        self.addCleanup(context.stop)
        return result

    def test_closed_without_socket_or_tunnel(self):
        with patch("vpn_stream.request") as outbound:
            for path in ("", self.path + "-missing", self.path):
                with patch.dict(os.environ, CUEHOUSE_VPN_SOCKET=path), \
                        patch("socket.if_nametoindex", side_effect=OSError):
                    with self.assertRaises(Hold):
                        stream_client.read_feed("https://public.invalid/feed", 8192)
                    with self.assertRaises(Hold):
                        with stream_client.channel("video", url="https://public.invalid/video.mp4"):
                            self.fail()
                    with self.assertRaises(Hold):
                        with stream_client.channel("segment", url="https://public.invalid/video.ts"):
                            self.fail()
            outbound.assert_not_called()

    def test_https_is_interface_bound(self):
        with patch("socket.socket") as factory:
            sock = factory.return_value
            sock.setsockopt.side_effect = OSError
            with self.assertRaises(OSError):
                vpn_stream._connect(ipaddress.ip_address("1.1.1.1"), 4)
            sock.setsockopt.assert_called_once_with(socket.SOL_SOCKET, socket.SO_BINDTODEVICE, b"tun0\0")
            sock.connect.assert_not_called()
            sock.close.assert_called_once()

    def test_private_destinations_rejected(self):
        with patch("vpn_stream._connect") as connect, patch("socket.getaddrinfo") as dns:
            for url in ("https://127.0.0.1/x", "https://[::1]/x", "http://example.org/test"):
                with self.assertRaises(Hold):
                    stream_client.read_feed(url, 1024)
            connect.assert_not_called()
            dns.assert_not_called()
        with patch("vpn_stream._https") as https:
            response = https.return_value.getresponse.return_value.__enter__.return_value
            response.status = 200
            response.read.return_value = json.dumps({
                "Status": 0, "Answer": [{"type": 1, "data": "1.1.1.1"}, {"type": 1, "data": "10.0.0.1"}]
            }).encode()
            with self.assertRaises(Hold):
                vpn_stream._resolve("public.invalid", 3)
            https.assert_called_once_with("cloudflare-dns.com", [ipaddress.ip_address("1.1.1.1")], 3)

    def test_directory_uses_current_reader_configuration(self):
        root = Path(self.path).parent
        self.enter_patch(patch("vpn_stream.__file__", str(root / "vpn_stream.py")))
        self.enter_patch(patch("vpn_stream._resolve"))
        store = Store(root)
        self.addCleanup(store.db.close)
        directory = stream_client.Directory(store)
        config = root / "sites.json"
        store.put("stream_directory", "last", dict(sites=[dict(name="Legacy")], checked=123))
        self.assertEqual(directory.status()["sites"], [])
        url = "https://film.invalid/home"
        config.write_text(json.dumps([["Films", "Movies", url]]))
        with patch("vpn_stream.request") as outbound:
            response = outbound.return_value.__enter__.return_value
            response.status = 200
            response.headers.get_content_type.return_value = "text/html"
            html = b" " * 10800 + b"<title>Films</title>"
            response.read.side_effect = lambda limit: html[:limit]
            self.assertEqual(directory.status()["sites"][0]["status"], "untested")
            outbound.assert_not_called()
            checked = directory.status(check=True)
            self.assertEqual(checked["sites"][0]["status"], "responded")
            self.assertEqual(checked, directory.status(check=True))
            outbound.assert_called_once_with(url, timeout=4)
            config.write_text(json.dumps([["Films", "Movies", url + "/new"]]))
            self.assertEqual(directory.status()["checked"], 0)
            self.assertEqual(directory.status(check=True)["sites"][0]["address"], url + "/new")
            with patch("socket.if_nametoindex", side_effect=OSError):
                self.assertEqual(directory.status(check=True), dict(vpn=False, checked=0, sites=[]))
            self.assertEqual(outbound.call_count, 2)

    def test_invalid_directories_never_fetch(self):
        config = Path(self.path).with_name("sites.json")
        self.enter_patch(patch("vpn_stream.__file__", str(config.with_suffix(".py"))))
        self.enter_patch(patch("vpn_stream._resolve"))
        row = ["Movies", "Movies", "https://film.invalid/"]
        with patch("vpn_stream.request") as outbound:
            for raw in ["{", "{}", json.dumps([row, row]), json.dumps([row] * 21),
                        json.dumps([["Invalid", "Games", row[2]]])]+[
                            json.dumps([["Movie", "Movies", url]]) for url in (
                                "http://film.invalid/", "https://127.0.0.1/", "https://user@film.invalid/",
                                "https://film.invalid/?query=hidden", "https://film.invalid/#fragment")]:
                config.write_text(raw)
                with stream_client.channel("sites") as (meta, _):
                    self.assertTrue(meta["directory_error"])
                    self.assertEqual(meta["sites"], [])
            outbound.assert_not_called()

    def test_site_check_distinguishes_blocked_and_stopped_pages(self):
        site = dict(address="https://example.invalid/")
        for code, title, expected in [(200, "Just a moment...", "restricted"),
                                      (200, "Sorry, the website has been stopped", "unavailable"),
                                      (200, "Domain is for sale", "unavailable"),
                                      (200, "", "unavailable"), (301, "Moved", "redirect"),
                                      (403, "No", "restricted"), (200, "Movies", "responded")]:
            with patch("vpn_stream.request") as outbound:
                response = outbound.return_value.__enter__.return_value
                response.status = code
                response.headers.get_content_type.return_value = "text/html"
                response.read.return_value = f"<title>{title}</title>".encode()
                result = vpn_stream.check_site(site)
                self.assertEqual((result["code"], result["status"]), (code, expected))
                outbound.assert_called_once()

        with patch("vpn_stream.request", side_effect=TimeoutError):
            self.assertEqual(vpn_stream.check_site(site)["status"], "timeout")

    def test_anime_metadata_distinguishes_series_and_airing_progress(self):
        movie = dict(id=11, title=dict(english="Orion: Film"), format="MOVIE",
                     isAdult=False, status="FINISHED", episodes=1, seasonYear=2025)
        season = dict(id=12, title=dict(english="Orion Season 2", romaji="Orion 2nd Season"),
                      synonyms=["Orion 2nd Season", "Orion II"], startDate={"year": 2026},
                      status="RELEASING", format="TV", season="FALL", episodes=13, isAdult=False,
                      nextAiringEpisode=dict(episode=13, airingAt=12345), averageScore=83,
                      description="Two <i>friends</i><br> &amp; a planet.", genres=["Fantasy"],
                      coverImage=dict(large=vpn_stream.COVER_BASE + "bx12-cover.png"),
                      streamingEpisodes=[dict(site="Stream"), dict(site="Stream")])
        first = dict(id=10, title=dict(romaji="Orion"), isAdult=False, format="TV",
                     status="FINISHED", episodes=24, seasonYear=2024)
        records = [dict(movie, isAdult=True), season, first]
        directory = stream_client.Directory(None)
        with patch("vpn_stream.request") as outbound:
            response = outbound.return_value.__enter__.return_value
            response.status = 200
            response.read.return_value = json.dumps({"data": {"Page": {"media": records}}}).encode()
            rows = directory.anime("Orion")
            self.assertEqual([r["id"] for r in rows], [10, 12, 11])
            original, sequel, film = rows
            self.assertEqual(original["aired"], 24)
            self.assertEqual(film["format"], "MOVIE")
            self.assertTrue(film["adult"])
            self.assertEqual((sequel["episodes"], sequel["aired"], sequel["nextEpisode"]), (13, 12, 13))
            self.assertEqual((sequel["nextAt"], sequel["year"], sequel["season"]), (12345, 2026, "FALL"))
            self.assertEqual(sequel["aliases"], ["Orion 2nd Season", "Orion II"])
            self.assertEqual(sequel["poster"], "/anime-cover/bx12-cover.png")
            self.assertEqual(sequel["synopsis"], "Two friends & a planet.")
            self.assertEqual(sequel["providers"], [dict(name="Stream", count=2)])
            self.assertNotIn(vpn_stream.COVER_BASE, json.dumps(rows))
            self.assertEqual(directory.anime(" ORION "), rows)
            with self.assertRaises(Hold):
                directory.anime("other")
            outbound.assert_called_once()
            self.assertEqual(outbound.call_args.args[0], "https://graphql.anilist.co/")
            query = json.loads(outbound.call_args.kwargs["body"])
            self.assertNotIn("isAdult:", query["query"])
            self.assertEqual(query["variables"], {"q": "Orion"})

    def test_anime_no_guesses_for_unknown_dates_or_untrusted_art(self):
        record = dict(id=123, title=dict(english="Test"), isAdult=False, episodes=12)
        for state, expected in [("NOT_YET_RELEASED", 0), ("RELEASING", None), ("HIATUS", None)]:
            self.assertEqual(vpn_stream.anime_row(dict(record, status=state))["aired"], expected)
        for url in ("https://example.invalid/non-cover.jpg", vpn_stream.COVER_BASE + "x.png?private",
                    vpn_stream.COVER_BASE + "../x.jpg", vpn_stream.COVER_BASE + "x.svg"):
            row = vpn_stream.anime_row(dict(record, coverImage=dict(large=url)))
            self.assertEqual(row["poster"], "")

    def test_poster_is_limited_to_known_images_through_reader(self):
        directory = stream_client.Directory(None)
        name = "bx1234-cover.png"
        with patch("vpn_stream.request") as outbound:
            with self.assertRaises(Hold):
                directory.poster(name)
            for bad in ("../x.jpg", "https://example.invalid/a.png", "x.jpg?token=1", "x%2f.png", "a.svg"):
                with self.assertRaises(Hold):
                    with stream_client.channel("cover", filename=bad):
                        self.fail()
            outbound.assert_not_called()
            directory.anime_catalog.searches["test"] = (0, [dict(poster="/anime-cover/" + name)])
            response = outbound.return_value.__enter__.return_value
            response.status = 200
            response.getheader.return_value = "identity"
            response.headers.get_content_type.return_value = "image/png"
            data = b"\x89PNG\r\n\x1a\nfixture"
            response.read.return_value = data
            self.assertEqual(directory.poster(name), (data, "image/png"))
            outbound.assert_called_once_with(vpn_stream.COVER_BASE + name)
            for status, body in [(302, data), (200, b"<html>"), (200, data + b"A" * vpn_stream.COVER_LIMIT)]:
                response.status = status
                response.read.return_value = body
                with self.assertRaises(Hold):
                    directory.poster(name)
            with patch("socket.if_nametoindex", side_effect=OSError):
                outbound.reset_mock()
                with self.assertRaises(Hold):
                    directory.poster(name)
                outbound.assert_not_called()

    def test_movie_and_series_results_use_separate_vpn_lookup_and_fixed_art(self):
        directory = stream_client.Directory(None)
        movie = dict(name="Orion", type="movie", id="tt0123456", releaseInfo="2003",
                     poster="https://other.invalid/untrusted")
        series = dict(name="Orion", type="series", id="tt0123457", releaseInfo="2023–")
        calls = []

        @contextmanager
        def fixture(url, **kwargs):
            calls.append(url)
            response = Sample(200, "application/json")
            if "/catalog/movie/" in url:
                payload = dict(metas=[movie, dict(movie, id="invalid"), dict(movie, name="Different")])
            elif "/catalog/series/" in url:
                payload = dict(metas=[series])
            elif "graphql.anilist.co" in url:
                payload = dict(data={"Page": {"media": []}})
            else:
                self.fail("Unexpected request")
            response.read = lambda limit: json.dumps(payload).encode()
            yield response

        with patch("vpn_stream.request", fixture):
            self.assertEqual(directory.anime("Orion"), [])
            rows = directory.screen("Orion")
            self.assertEqual(directory.screen("ORION"), rows)
            self.assertEqual(len(calls), 3)
            self.assertEqual([(r["format"], r["year"]) for r in rows], [("MOVIE", 2003), ("SERIES", 2023)])
            self.assertNotIn("untrusted", json.dumps(rows))
            self.assertRegex(rows[1]["poster"], r"^/screen-cover/[a-f0-9]{32}$")
        with patch("vpn_stream.request") as outbound:
            for bad in ("tt0123457", "0" * 32, "../x.jpg"):
                with self.assertRaises(Hold):
                    directory.screen_poster(bad)
            with self.assertRaises(Hold):
                vpn_stream.screen_cover("tt0123457?x")
            outbound.assert_not_called()
            response = outbound.return_value.__enter__.return_value
            response.status = 200
            response.getheader.return_value = "identity"
            response.headers.get_content_type.return_value = "image/jpeg"
            response.read.return_value = b"\xff\xd8\xffexample"
            data, mime = directory.screen_poster(rows[1]["poster"].split("/")[-1])
            self.assertEqual((data, mime), (response.read.return_value, "image/jpeg"))
            outbound.assert_called_once_with("https://images.metahub.space/poster/medium/tt0123457/img")

    def test_catalog_partial_failure_and_vpn_loss(self):
        @contextmanager
        def one_up(url, **kwargs):
            if "/catalog/movie/" in url:
                raise TimeoutError
            response = Sample(200, "application/json")
            response.read = lambda limit: b'{"metas":[{"name":"Orion","type":"series","id":"tt0123456"}]}'
            yield response

        with patch("vpn_stream.request", one_up):
            self.assertEqual(stream_client.Directory(None).screen("Orion")[0]["format"], "SERIES")
        with patch("vpn_stream.request", side_effect=TimeoutError):
            with self.assertRaises(Hold):
                stream_client.Directory(None).screen("Orion")
        with patch("vpn_stream.request") as outbound, patch("socket.if_nametoindex", side_effect=OSError):
            with self.assertRaises(Hold):
                stream_client.Directory(None).screen("Orion")
            outbound.assert_not_called()

    def test_seasons_only_for_known_series_and_released_numbered_episodes(self):
        directory = stream_client.Directory(None)
        ident = "tt0123456"
        series = dict(id=ident, format="MOVIE")
        directory.screen_catalog.searches["show"] = (0, [series])
        with patch("vpn_stream.request") as outbound:
            for invalid in (ident, "tt0123457", "tt0123456/other", None):
                with self.assertRaises(Hold):
                    directory.seasons(invalid)
            with self.assertRaises(Hold):
                vpn_stream.seasons("tt0123456?other")
            outbound.assert_not_called()
            series["format"] = "SERIES"
            released = "2020-03-01T05:00:00.000Z"
            videos = [dict(season=s, episode=e, released=released)
                      for s, e in [(2, 3), (1, 1), (2, 1), (2, 3), (0, 2), (1, 0), (True, 9), (None, 1)]]
            videos += [dict(season=2, episode=4, released=s)
                       for s in (None, "unknown", "2999-01-01T00:00:00Z")]
            response = outbound.return_value.__enter__.return_value
            response.status = 200
            response.headers.get_content_type.return_value = "application/json"
            meta = dict(type="series", id=ident, videos=videos)
            response.read.return_value = json.dumps(dict(meta=meta)).encode()
            self.assertEqual(directory.seasons(ident), [dict(season=1, episodes=[1]),
                                                       dict(season=2, episodes=[1, 3])])
            outbound.assert_called_once_with("https://v3-cinemeta.strem.io/meta/series/tt0123456.json")
            meta["id"] = "tt0123457"
            response.read.return_value = json.dumps(dict(meta=meta)).encode()
            with self.assertRaises(Hold):
                directory.seasons(ident)

    def test_ranked_anime_preserves_source_order_and_known_cover(self):
        directory = stream_client.Directory(None)
        title = dict(id=42, title=dict(english="Zeta"), isAdult=False, format="MOVIE",
                     coverImage=dict(large=vpn_stream.COVER_BASE + "bx42-cover.png"))
        second = dict(title, id=8, format="TV", title=dict(english="Alpha"),
                      coverImage=dict(large=vpn_stream.COVER_BASE + "bx8-cover.png"))
        records = [dict(title, id=1, isAdult=True), title, title, second]
        with patch("vpn_stream.request") as outbound:
            response = outbound.return_value.__enter__.return_value
            response.status = 200
            response.read.return_value = json.dumps({"data": {"Page": {"media": records}}}).encode()
            rows = directory.trending("anime")
            self.assertEqual([r["id"] for r in rows], [1, 42, 8])
            self.assertEqual(rows[0]["poster"], "/anime-cover/bx42-cover.png")
            self.assertEqual(directory.trending("anime"), rows)
            outbound.assert_called_once()
            document = json.loads(outbound.call_args.kwargs["body"])["query"]
            self.assertIn("TRENDING_DESC", document)
            self.assertNotIn("isAdult:", document)
            self.assertNotIn("search:", document)
            response.getheader.return_value = "identity"
            response.headers.get_content_type.return_value = "image/png"
            response.read.return_value = b"\x89PNG\r\n\x1a\nexample"
            self.assertEqual(directory.poster("bx42-cover.png")[1], "image/png")

    def test_screen_rankings_have_bounded_metadata_posters_and_episodes(self):
        directory = stream_client.Directory(None)
        rows = [dict(id=f"tt{i:07}", name=f"Title {i}", type="series", releaseInfo="2024–",
                     imdbRating="8.1", genres=["Adventure"], poster="https://other.invalid/hidden")
                for i in range(1, 21)]
        with patch("vpn_stream.request") as outbound:
            for invalid in ("all", None, "../movie", ["movie"]):
                with self.assertRaises(Hold):
                    directory.trending(invalid)
                with self.assertRaises(Hold):
                    vpn_stream.trending(invalid)
            outbound.assert_not_called()
            response = outbound.return_value.__enter__.return_value
            response.status = 200
            response.headers.get_content_type.return_value = "application/json"
            response.read.return_value = json.dumps({"metas": rows}).encode()
            shows = directory.trending("series")
            outbound.assert_called_once_with("https://cinemeta-catalogs.strem.io/top/catalog/series/top.json",
                                             timeout=5)
            self.assertEqual(len(shows), 12)
            self.assertEqual(shows[-1]["title"], "Title 12")
            self.assertEqual(shows[0]["score"], 81)
            self.assertEqual(shows[0]["genres"], ["Adventure"])
            self.assertNotIn("other.invalid", json.dumps(shows))
            self.assertEqual(directory.screen_catalog.lookup(shows[0]["poster"])["id"], "tt0000001")
            response.read.return_value = b'{"meta":{"type":"series","id":"tt0000001","videos":[]}}'
            self.assertEqual(directory.seasons("tt0000001"), [])
            with self.assertRaises(Hold):
                directory.seasons("tt0000013")

    def test_rankings_are_independent_and_recover_after_provider_failure(self):
        directory = stream_client.Directory(None)
        first = [dict(id="tt0000001", title="First", format="MOVIE")]
        second = [dict(id="tt0000002", title="Second", format="MOVIE")]
        with patch("stream_client.time") as timer, patch("vpn_stream.trending") as upstream:
            upstream.side_effect = [first, TimeoutError, TimeoutError, second, TimeoutError]
            timer.monotonic.return_value = 1
            self.assertEqual(directory.trending("movie"), first)
            with self.assertRaises(Hold):
                directory.trending("series")
            timer.monotonic.return_value = 800
            self.assertEqual(directory.trending("movie"), first)
            self.assertEqual(upstream.call_count, 2)
            timer.monotonic.return_value = 902
            self.assertEqual(directory.trending("movie"), first)
            timer.monotonic.return_value = 920
            self.assertEqual(directory.trending("movie"), first)
            self.assertEqual(upstream.call_count, 3)
            timer.monotonic.return_value = 965
            self.assertEqual(directory.trending("movie"), second)
            timer.monotonic.return_value = 90000
            with self.assertRaises(Hold):
                directory.trending("movie")
            self.assertEqual(upstream.call_count, 5)

    def test_encoder_uses_vpn_ranges_and_closes_reader(self):
        from http.client import HTTPConnection
        from urllib.parse import urlsplit

        @contextmanager
        def channel(op, **params):
            self.assertEqual(op, "video")
            self.assertEqual(params["url"], "https://public.invalid/episode.mp4")
            self.assertEqual(params["span"], "bytes=2-4")
            yield dict(size=3, span="bytes 2-4/10"), io.BytesIO(b"xyz")

        with patch("stream_client.channel", channel), stream_client.encoder_input(
                "https://public.invalid/episode.mp4") as address:
            url = urlsplit(address)
            conn = HTTPConnection(url.hostname, url.port, timeout=2)
            self.addCleanup(conn.close)
            conn.request("GET", url.path, headers={"Range": "bytes=2-4"})
            response = conn.getresponse()
            self.assertEqual(response.status, 206)
            self.assertEqual(response.read(), b"xyz")
        with self.assertRaises(OSError):
            conn.connect()

    def test_chart_matches_distinct_feeds_and_exact_titles(self):
        match = stream_client.Directory.chart_matches
        rows = [dict(title="Pony", year=2025)]
        releases = [dict(title="Pony.S09E01", source=name) for name in ("A", "A", "B")]
        releases.extend([dict(title="Pony Club S09E01", source="C"),
                         dict(title="Pony 2024", source="D"), dict(title="Pony 2025", source="E")])
        self.assertEqual(match("series", rows, releases)[0]["feedCount"], 2)
        self.assertEqual(match("movie", rows, releases)[0]["feedCount"], 1)
        self.assertEqual(match("anime", rows, []), rows)

    def test_top_ten_uses_one_snapshot_per_utc_day(self):
        with tempfile.TemporaryDirectory() as root:
            store = Store(Path(root))
            self.addCleanup(store.db.close)
            directory = stream_client.Directory(store)
            def rows(start):
                return [dict(id=i, title=str(i)) for i in range(start, start + 12)]
            with patch.object(directory, "trending") as current, patch("stream_client.time.time") as clock:
                for day in (1, 20, 21, 30):
                    clock.return_value = day * 86400
                    current.return_value = rows(day)
                    directory.top_ten("anime", 7)
                clock.return_value = 31 * 86400
                current.return_value = rows(30)
                week = directory.top_ten("anime", 7)
                month = directory.top_ten("anime", 30)
                self.assertEqual(len(week), 10)
                self.assertEqual(week[0]["id"], 30)
                self.assertIn(21, [r["id"] for r in month])
                self.assertNotIn(21, [r["id"] for r in week])
                self.assertEqual(len(store.all("chart_days")["anime"]), 4)
                self.assertIn(21, [r["id"] for r in directory.anime_catalog.known_rows()])
                with self.assertRaises(Hold):
                    directory.top_ten("anime", 0)

    def test_rankings_no_external_requests_without_tunnel(self):
        directory = stream_client.Directory(None)
        with patch("vpn_stream.request") as outbound, patch("socket.if_nametoindex", side_effect=OSError):
            for kind in ("series", "anime", "movie"):
                with self.assertRaises(Hold):
                    directory.trending(kind)
            outbound.assert_not_called()

    def test_range_validation(self):
        for response in (Sample(302), Sample(200), Sample(mime="text/html"),
                         Sample(span="bytes 1-4/8"), Sample(span="bytes 0-3/3")):
            with self.assertRaises(Hold):
                vpn_stream.video_meta(response, "bytes=0-3")
        self.assertEqual(vpn_stream.video_meta(Sample(span="bytes 4-7/8"), "bytes=-4")["size"], 4)

    def test_range_round_trip(self):
        @contextmanager
        def fixture(*args):
            yield Sample()
        with patch("vpn_stream.request", fixture):
            for head in (False, True):
                with stream_client.channel("video", url="https://public.invalid/a.mp4",
                                           span="bytes=0-3", head=head) as (meta, source):
                    self.assertEqual(meta, dict(span="bytes 0-3/8", size=4))
                    self.assertEqual(source.read(), b"" if head else b"test")

    def test_bad_range_never_leaves_reader(self):
        with patch("vpn_stream.request") as outbound:
            with self.assertRaises(Hold):
                with stream_client.channel("video", url="https://public.invalid/a.mp4", span="bytes=0-1,3-4"):
                    self.fail()
            outbound.assert_not_called()
