"""Integration tests with disposable media and local HTTP services only."""
import http.client
import json
import os
import re
import subprocess
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

import media
from manifest import manifest
from cuehouse import Cuehouse
from server import Server
from services import Hold

TITLE = "Polar.Day.S01E03.1080p"
NAME = TITLE + ".mp4"


def encode(obj):
    if isinstance(obj, bytes):
        return str(len(obj)).encode() + b":" + obj
    if isinstance(obj, int):
        return b"i%d" % obj + b"e"
    if isinstance(obj, list):
        return b"l" + b"".join(map(encode, obj)) + b"e"
    return b"d" + b"".join(encode(k) + encode(obj[k]) for k in sorted(obj)) + b"e"


def torrent(size, **changes):
    info = {b"name": NAME.encode(), b"length": size, b"piece length": 16384,
            b"pieces": b"x" * (20 * ((size + 16383) // 16384))}
    info.update({k.encode(): v for k, v in changes.items()})
    return encode({b"announce": b"https://tracker.invalid/announce", b"info": info})


class Fixtures(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def dispatch(self):
        test = self.server.test
        path = self.path.partition("?")[0]
        body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
        test.calls.append(path)
        responses = {
            "/api/v2/torrents/fetchMetadata": {"info": {"files": test.files}},
            "/api/v2/torrents/saveMetadata": test.meta,
            "/api/v2/auth/login": b"Ok.",
            "/api/v2/app/version": b"v5.1.0",
            "/api/v2/torrents/info": test.jobs,
            "/api/v2/torrents/files": test.files,
            "/api/v2/torrents/start": b"",
        }
        if path == "/api/v2/torrents/add":
            test.submission = body
            tag = re.search(rb"cuehouse-[a-f0-9]{32}", body)[0].decode()
            test.jobs.append(dict(hash=test.digest, tags=tag, state="stoppedDL",
                                  save_path=test.app.save + "/" + tag, auto_tmm=False,
                                  total_size=test.size, size=test.size, completed=0,
                                  progress=0, downloaded=0, amount_left=test.size,
                                  name=TITLE, dlspeed=0))
            test.jobs[-1].update(test.extra)
            data = b"Ok."
        elif path not in responses or test.error == path:
            self.send_error(500, "private-value")
            return
        else:
            data = responses[path]
        if not isinstance(data, bytes):
            data = json.dumps(data).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    do_GET = do_POST = dispatch


class Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.root = Path(cls.tmp.name)
        cls.clip = cls.root / "movies/Solstice/film.mp4"
        cls.clip.parent.mkdir(parents=True)
        (cls.root / "tv").mkdir()
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=160x90:r=24",
                        "-f", "lavfi", "-i", "sine=frequency=440", "-t", "2", "-c:v", "libx264",
                        "-threads", "1", "-c:a", "aac", "-movflags", "+faststart", cls.clip], check=True)
        subprocess.run(["ffmpeg", "-v", "error", "-i", cls.clip, "-c", "copy",
                        cls.root / "tv/Polar.Day.S01E01.mkv"], check=True)
        cls.size = cls.clip.stat().st_size
        cls.meta = torrent(cls.size)
        cls.digest = manifest(cls.meta, dict(title=TITLE, size=cls.size))[0]
        cls.mock = ThreadingHTTPServer(("127.0.0.1", 0), Fixtures)
        cls.url = f"http://127.0.0.1:{cls.mock.server_port}"
        threading.Thread(target=cls.mock.serve_forever, daemon=True).start()
        cls.server = Server(("127.0.0.1", 0), None)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        for s in [cls.mock, cls.server]:
            s.shutdown()
            s.server_close()
        cls.tmp.cleanup()

    def setUp(self):
        state = self.root / self._testMethodName
        state.mkdir()
        secret = state / "secret"
        secret.write_text("private-value")
        env = dict(MEDIA_ROOT=str(self.root), INCOMING_ROOT=str(state), DATA_DIR=str(state),
                   QBIT_SAVE_PATH="/private", QBIT_URL=self.url, QBIT_TRUST_LOOPBACK="0")
        for field in ["QBIT_USERNAME", "QBIT_PASSWORD"]:
            env[field + "_FILE"] = str(secret)
        config = patch.dict(os.environ, env)
        config.start()
        self.addCleanup(config.stop)
        self.app = self.server.app = Cuehouse()
        self.addCleanup(self.app.store.db.close)
        self.addCleanup(self.app.pool.shutdown)
        self.source = self.app.sources.add(dict(name="North", kind="rss", url="https://north.invalid/feed"))
        self.sid = self.source["id"]
        self.offer = f'<item><title>{TITLE}</title><size>{self.size}</size><link>https://north.invalid/one.torrent</link></item>'
        self.feed = f"<rss><channel>{self.offer}</channel></rss>".encode()
        def read(address, limit):
            if address == "https://north.invalid/feed":
                if self.error == "feed":
                    raise Hold("Source timed out.")
                return self.feed
            if address == "https://north.invalid/one.torrent":
                return self.meta
            raise AssertionError("No other remote reads expected")
        fixture = patch("sources._read", side_effect=read)
        fixture.start()
        self.addCleanup(fixture.stop)
        self.mock.test = self
        self.app.scan()
        self.error = None
        self.jobs, self.calls, self.extra = [], [], {}
        self.files = [dict(index=0, name=NAME, priority=1, size=self.size, progress=0)]
        self.movie = next(i for i, e in self.app.library.items() if e["kind"] == "Movie")

    def request(self, path, data=None, status=200, **headers):
        conn = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=10)
        if data is not None:
            headers = {"Origin": "http://localhost:19248", "X-Cuehouse": self.app.token,
                       "Content-Type": "application/json", **headers}
        conn.request("POST" if data is not None else "GET", path, json.dumps(data) if data is not None else None,
                     {"Host": "localhost:19248", **headers})
        response = conn.getresponse()
        payload = response.read()
        conn.close()
        self.assertEqual(response.status, status, payload[:300])
        if path.startswith("/frame/") and status == 200:
            self.assertEqual(response.getheader("Content-Type"), "image/jpeg")
            self.assertEqual(response.getheader("Cache-Control"), "no-store")
        if response.getheader("Content-Type") == "application/json":
            for private in [b"private-value", b"/private", str(self.root).encode(), b"download?", b"save_path"]:
                self.assertNotIn(private, payload)
            return json.loads(payload)
        return payload

    def test_trusted_local_client(self):
        with patch.dict(os.environ, QBIT_TRUST_LOOPBACK="1", QBIT_USERNAME_FILE="", QBIT_PASSWORD_FILE=""):
            self.assertEqual(self.app.queue(), {"state": "Connected", "rows": []})
            self.assertEqual(self.calls, ["/api/v2/app/version", "/api/v2/torrents/info"])
            self.app.q.base = "https://example.invalid"
            with self.assertRaises(Hold):
                self.app.queue()
            self.assertEqual(len(self.calls), 2)
        self.app.q.base = self.url
        self.app.queue()
        self.assertIn("/api/v2/auth/login", self.calls)

    def test_launcher_link_loads_only_shell(self):
        nav = {"Sec-Fetch-Site": "cross-site", "Sec-Fetch-Dest": "document",
               "Sec-Fetch-Mode": "navigate", "Sec-Fetch-User": "?1"}
        self.assertIn(b"<title>Cuehouse</title>", self.request("/", **nav))
        for path in ("/api/home", "/api/catalog", "/healthz", "/?other"):
            self.request(path, status=403, **nav)
        self.request("/", status=403, Host="other.invalid", **nav)
        del nav["Sec-Fetch-User"]
        self.request("/", status=403, **nav)

    def test_access_origin_requires_an_explicit_loopback_host(self):
        host = "watch.example.org"
        with patch.dict(os.environ, CUEHOUSE_ACCESS_HOST=host):
            with self.assertRaises(ValueError):
                Server(("0.0.0.0", 0), None)
            with Server(("127.0.0.1", 0), None) as server:
                self.assertEqual(server.access_host, host)
        for invalid in ["*.example.org", "watch.localhost", "https://example.org", "site.org:443", "a.org/b"]:
            with patch.dict(os.environ, CUEHOUSE_ACCESS_HOST=invalid), self.assertRaises(ValueError):
                Server(("127.0.0.1", 0), None)

    def test_access_navigation_api_and_video(self):
        host = "watch.example.org"
        headers = {"Host": host, "X-Forwarded-Proto": "https", "Cf-Access-Jwt-Assertion": "fixture"}
        self.request("/api/home", status=403, **headers)
        with patch.object(self.server, "access_host", host):
            self.request("/", status=403, Host=host)
            for key, bad in [("Host", "other.example.org"), ("X-Forwarded-Proto", "http"),
                             ("Cf-Access-Jwt-Assertion", ""), ("Origin", "http://" + host)]:
                self.request("/api/home", status=403, **{**headers, key: bad})
            nav = {**headers, "Sec-Fetch-Site": "cross-site", "Sec-Fetch-Dest": "document",
                   "Sec-Fetch-Mode": "navigate"}
            self.assertIn(b"<title>Cuehouse</title>", self.request("/", **nav))
            self.request("/api/home", status=403, **nav)
            self.request("/play/" + self.movie, status=403, **nav)
            same = {**headers, "Origin": "https://" + host, "Sec-Fetch-Site": "same-origin"}
            self.assertIn("library", self.request("/api/home", **same))
            self.request("/api/scan", {}, **same)
            self.request("/api/scan", {}, status=403, **{**same, "X-Cuehouse": ""})
            self.request("/api/scan", {}, status=403, **headers)
            self.assertEqual(self.request("/play/" + self.movie, status=206, Range="bytes=0-9", **same),
                             self.clip.read_bytes()[:10])
            self.assertIn("library", self.request("/api/home", Host="cuehouse.localhost:19248"))

    def test_origin_and_csrf(self):
        self.request("/api/home", status=403, Host="other.invalid")
        self.request("/api/home", status=403, **{"Sec-Fetch-Site": "cross-site"})
        self.request("/api/scan", {}, status=403, Origin="http://other.invalid")
        self.request("/api/scan", {}, status=403, **{"X-Cuehouse": ""})
        self.request("/api/scan", {})
        self.request("/../server.py", status=404)

    def test_stream_routes_are_private_and_separate(self):
        # Exercise both the Mac-specific address and the original loopback origin.
        hostname = "cuehouse.localhost:19248"
        headers = {"Host": hostname, "Origin": "http://" + hostname, "Sec-Fetch-Site": "same-origin"}
        self.request("/api/home", Host="unrelated.localhost:19248", status=403)
        self.request("/api/home", Host=hostname, Origin="http://localhost:19248", status=403)
        private = "https://video.invalid/a.mp4?token=private-value"
        result = self.request("/api/stream_add", dict(name="Film", kind="video", url=private), **headers)
        listing = self.request("/api/home", **headers)["streams"]
        self.assertEqual(self.request("/api/streams"), listing)
        ident = listing["items"][0]["id"]
        self.assertEqual(self.app.streams.resolve(ident), private)
        with patch.dict(os.environ, CUEHOUSE_VPN_SOCKET=""):
            self.assertFalse(self.request("/api/stream_status")["vpn"])
            self.request("/watch/" + ident, status=409)
            self.request("/watch/sample", status=409)
        self.request("/api/progress", dict(id=ident, position=2, duration=10, done=False))
        self.request("/api/stream_remove", dict(id=result["id"]), **headers)
        self.request("/watch/" + ident, status=409)
        self.assertEqual(self.request("/api/streams"), {"items": [], "sources": []})
        self.assertEqual(self.calls, [])
        self.assertFalse(self.app.store.all("jobs"))

    def test_saved_catalog_is_separate_from_jobs(self):
        movie = dict(id="tt123", title="Rain & Snow?", saved=True, movie=True, poster="https://invalid.test/")
        self.assertEqual(self.request("/api/collect", movie)["poster"], "")
        self.assertEqual(self.request("/api/home")["collection"]["tt123"]["title"], movie["title"])
        self.request("/api/collect", dict(movie, saved=False))
        self.assertEqual(self.request("/api/home")["collection"], {})
        self.assertFalse(self.jobs)

    def test_season_batch(self):
        args = dict(title="Polar Day", season=1, episodes=[1, 3, 3])
        self.request("/api/batch", dict(args, episodes=[3, -1]), status=409)
        self.assertFalse(self.app.requests.list())
        for _ in range(2):
            self.assertEqual(self.request("/api/batch", args)["count"], 2)
        rows = self.app.requests.list()
        self.assertEqual(sorted(r["episode"] for r in rows), [1, 3])
        for row in rows:
            self.app.requests.process(row["id"])
        self.assertEqual({r["state"] for r in self.app.requests.list()}, {"ready", "transferring"})
        self.assertEqual(len(self.jobs), 1)
        self.assertEqual(self.request("/api/queue")["rows"][0]["request"],
                         next(r["id"] for r in rows if r["episode"] == 3))

    def test_phone_playlist(self):
        prefix = "/phone/" + self.movie + "/"
        playlist = self.request(prefix + "index.m3u8?audio=0").decode()
        self.assertIn("0.ts?audio=0", playlist)
        self.assertNotIn("/tv/", playlist)
        self.assertEqual(self.request(prefix + "0.ts?audio=0")[0], 0x47)
        self.request(prefix + "0.ts?audio=999", status=409)
        self.request(prefix + "99.ts", status=409)

    def test_media(self):
        self.assertTrue(self.request("/healthz")["ok"])
        data = self.clip.read_bytes()
        self.assertEqual(self.request("/play/"+self.movie, status=206, Range="bytes=2-21"), data[2:22])
        self.assertEqual(self.request("/play/"+self.movie, status=206, Range="bytes=-40"), data[-40:])
        for value in ["bytes=99-3", "bytes=-0", "bytes=999999999-", "bytes=1-2,3-4"]:
            self.request("/play/"+self.movie, status=416, Range=value)
        self.assertTrue(self.request("/image/"+self.movie).startswith(b"\xff\xd8"))
        tv = next(i for i in self.app.library if i != self.movie)
        self.assertFalse(self.request("/api/probe/"+tv)["direct"])
        for suffix in ["", "?encode=1&start=0.25"]:
            output = self.request("/stream/"+tv+suffix)
            self.assertGreaterEqual(output.count(b"moof"), 3)
            subprocess.run(["ffmpeg", "-v", "error", "-xerror", "-i", "-", "-f", "null", "-"],
                           input=output, check=True)
        self.request("/api/progress", dict(id=tv, position=1, duration=2, done=False))
        self.request("/api/save", dict(id=tv, saved=True))
        other = Cuehouse()
        self.assertIn(tv, other.home()["saved"])
        self.assertEqual(other.home()["history"][tv]["position"], 1)
        other.store.db.close()

    def test_disconnect_releases_encoder_before_first_frame(self):
        # One slot makes a replacement request depend on the cancelled worker.
        slots = threading.BoundedSemaphore(1)
        path = "/stream/" + self.movie + "?encode=1"
        with patch.object(media, "SLOTS", slots):
            with subprocess.Popen(["sleep", "20"], stdout=subprocess.PIPE) as stalled:
                try:
                    with patch.object(media, "stream", return_value=stalled) as encoder:
                        conn = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=5)
                        conn.request("GET", path)
                        with conn.getresponse() as response:
                            self.assertEqual(response.status, 200)
                            self.request(path, status=409)
                        conn.close()
                        encoder.assert_called_once()
                        self.assertTrue(slots.acquire(timeout=2), "Cancelled encoder retained its slot")
                        slots.release()
                        self.assertIsNotNone(stalled.poll())
                finally:
                    stalled.kill()
            self.assertIn(b"moof", self.request(path))

    def test_timeline_frames(self):
        for ident in self.app.library:
            path = "/frame/" + ident
            first = self.request(path + "?at=0")
            later = self.request(path + "?at=1")
            self.assertTrue(first.startswith(b"\xff\xd8") and later.startswith(b"\xff\xd8"))
            self.assertNotEqual(first, later)
            size = subprocess.check_output(["ffprobe", "-v", "error", "-show_entries",
                                            "stream=width,height", "-of", "csv=p=0", "-"], input=later)
            self.assertEqual(size.strip(), b"256,144")
        self.assertFalse(list(self.app.data.glob("*.jpg")))
        self.assertFalse(self.app.home()["history"])
        self.assertFalse(self.calls)

    def test_timeline_guards(self):
        path = "/frame/" + self.movie
        with patch("media.frame") as extract:
            self.request("/frame/" + "0" * 32 + "?at=0", status=404)
            self.request(path + "?at=0", status=403, **{"Sec-Fetch-Site": "cross-site"})
            for query in ["", "at=-1", "at=1.5", "at=1&at=0", "at=2", "at=99999999999"]:
                self.request(path + "?" + query, status=409)
            with media.PREVIEW:
                self.request(path + "?at=0", status=409)
            extract.assert_not_called()
            extract.side_effect = subprocess.TimeoutExpired("private-value", 4)
            self.request(path + "?at=0", status=502)
        self.assertTrue(self.request(path + "?at=0").startswith(b"\xff\xd8"))

    def test_hevc(self):
        filename = self.root / "movies/Conversion.mkv"
        self.addCleanup(filename.unlink, missing_ok=True)
        subprocess.run(["ffmpeg", "-v", "error", "-i", self.clip, "-c:v", "libx265",
                        "-x265-params", "pools=none:frame-threads=1:log-level=error", "-c:a", "copy",
                        filename], check=True)
        self.app.scan()
        ident = next(i for i, e in self.app.library.items() if e["path"] == filename)
        self.assertFalse(self.request("/api/probe/"+ident)["copy"])
        self.assertTrue(self.request("/frame/"+ident+"?at=1").startswith(b"\xff\xd8"))
        output = self.request("/stream/"+ident)
        self.assertIn(b"avc1", output)
        subprocess.run(["ffmpeg", "-v", "error", "-xerror", "-i", "-", "-f", "null", "-"],
                       input=output, check=True)

    def test_local_catalog(self):
        rows = self.request("/api/catalog")
        self.assertEqual(len(rows), 2)
        self.assertIn("Solstice", [item["title"] for item in rows])
        self.assertNotIn("services", self.request("/api/home"))

    def test_feed(self):
        self.app.poll(self.source, dict(due=0))
        self.request("/api/follow", dict(title="Polar Day", season=1, after=2))
        self.assertTrue(self.request("/api/home")["recent"][0]["following"])
        self.error = "feed"
        for count in range(1, 6):
            prev = self.app.store.all("snapshots")[self.sid]
            self.app.poll(self.source, dict(prev, due=0))
            new = self.app.store.all("snapshots")[self.sid]
            self.assertEqual(new["failures"], count)
            self.assertIn("timed out", new["error"])
            self.assertEqual(len(new["rows"]), 1)
        self.assertIsNotNone(new["due"])
        self.request("/api/retry", dict(id=self.sid))
        self.assertEqual(self.app.store.all("snapshots")[self.sid]["due"], 0)
        self.assertFalse(self.jobs)

    def make_request(self, **args):
        row = self.request("/api/request", args)
        self.app.requests.process(row["id"])
        return self.app.requests.rows()[row["id"]]

    def test_ranked_download(self):
        spec = dict(title="Polar Day", season=1, episode=3)
        self.assertEqual(self.request("/api/picks", dict(spec, episode=2)), [])
        self.request("/api/download", dict(spec, episode=2), status=409)
        self.assertEqual(self.jobs, [])
        options = self.request("/api/picks", spec)
        self.assertEqual([r["quality"] for r in options], ["1080p"])
        self.assertNotIn("route", options[0])
        self.assertEqual(self.jobs, [])
        row = self.request("/api/download", spec)
        self.assertNotIn("ranked", row)
        self.app.requests.process(row["id"])
        self.assertEqual(self.request("/api/download", spec)["state"], "transferring")
        self.assertEqual(len(self.jobs), 1)
        self.assertNotIn("ranked", self.request("/api/requests")[0])
        job = self.app.store.all("jobs")[self.digest]
        job["incoming"] = "fixture"
        self.assertEqual(self.app.staged(job)["episode"], "S01E03")
        self.assertEqual(self.app.staged(job)["title"], "Polar Day")

    def test_display_episode_guard_also_catches_absolute_releases(self):
        self.feed = self.feed.replace(TITLE.encode(), b"Polar Day - 003 [1080p]")
        spec = dict(title="Polar Day", season=1, episode=3)
        row = self.request("/api/download", spec)
        record = self.app.requests.rows()[row["id"]]
        offer = record["ranked"][0]
        # The original release has an absolute episode marker rather than SxxExx.
        self.assertEqual(offer["title"], "Polar Day - 003 [1080p]")
        self.app.store.put("jobs", "old", dict(episodeKey="polar day s01e03"))
        self.app.tickets["fixture"] = (10**10, offer, self.meta, self.digest, NAME, self.size)
        with self.assertRaisesRegex(Hold, "Episode already submitted"):
            self.app.confirm("fixture", row["id"])
        self.assertFalse(self.jobs)

    def test_retry_verifies_existing_file_only(self):
        spec = dict(title="Polar Day", season=1, episode=3)
        row = self.request("/api/download", spec)
        self.app.requests.process(row["id"])
        job = self.app.store.all("jobs")[self.digest]
        self.app.store.put("jobs", self.digest, dict(job, state="Held · media verification failed"))
        self.app.requests.reconcile()
        retry = self.request("/api/retry_request", dict(id=row["id"]))
        self.assertEqual(retry["state"], "transferring")
        self.assertEqual(self.app.store.all("jobs")[self.digest]["state"], "Transferring")
        self.app.requests.process(row["id"])
        self.assertEqual(self.calls.count("/api/v2/torrents/start"), 1)

    def test_title_request(self):
        params = dict(title="Polar Day", kind="episode", season=1, episode=3, quality="1080p")
        result = self.make_request(**params)
        self.assertEqual(result["state"], "transferring", result)
        self.assertEqual(self.make_request(**params)["id"], result["id"])
        self.assertEqual(self.calls.count("/api/v2/torrents/start"), 1)
        self.request("/api/cancel_request", {"id":result["id"]}, status=409)
        other = Cuehouse()
        self.assertEqual(other.requests.list()[0]["state"], "transferring")
        other.store.db.close()
        other.pool.shutdown()

    def test_release_request(self):
        result = self.request("/api/search", {"query":"Polar Day"})[0]
        self.assertTrue(result["checkable"])
        self.assertNotIn("route", result)
        request = self.make_request(offerId=result["id"])
        self.assertEqual(request["state"], "transferring")
        self.assertNotIn("selected", self.request("/api/requests")[0])
        self.assertEqual(len(self.jobs), 1)

    def test_no_match_and_duplicate_library(self):
        self.assertEqual(self.make_request(title="Solstice", kind="movie")["state"], "ready")
        params = dict(title="Polar Day", kind="episode", season=1, episode=1)
        self.assertEqual(self.make_request(**params)["state"], "ready")
        waiting = self.make_request(title="Polar Day S01E02")
        self.assertEqual(waiting["state"], "waiting")
        self.assertEqual(self.make_request(title="Polar Day S01E03", quality="720p")["state"], "waiting")
        self.assertEqual(self.make_request(title="Polar", kind="movie")["state"], "waiting")
        self.assertEqual(self.request("/api/cancel_request", {"id":waiting["id"]})["state"], "cancelled")
        self.assertFalse(self.jobs)

    def test_ambiguous_releases(self):
        offers = self.offer.replace(TITLE, "Polar.Day.1998.1080p")+self.offer.replace(TITLE, "Polar.Day.2020.1080p")
        self.feed = f"<rss><channel>{offers}</channel></rss>".encode()
        self.assertEqual(self.make_request(title="Polar Day", kind="movie")["state"], "review")
        self.assertFalse(self.jobs)

    def test_series_and_stop(self):
        self.app.poll(self.source, dict(due=0))
        series = self.make_request(title="Polar Day", kind="series")
        self.assertEqual(series["state"], "waiting")
        child, = (r for r in self.app.requests.list() if r.get("parent"))
        self.assertEqual((child["season"], child["episode"]), (1,3))
        self.request("/api/cancel_request", {"id":series["id"]})
        self.app.requests.process(child["id"])
        self.assertFalse(self.jobs)
        self.assertEqual(self.app.requests.rows()[child["id"]]["state"], "cancelled")

    def test_source_changes_invalidate_offers(self):
        self.app.poll(self.source, dict(due=0))
        result = self.request("/api/home")["recent"][0]
        self.request("/api/source_edit", dict(id=self.sid,enabled=False))
        self.assertFalse(self.request("/api/home")["recent"])
        self.request("/api/request", dict(offerId=result["id"]), status=409)
        self.request("/api/source_remove", dict(id=self.sid))
        self.assertFalse(self.request("/api/home")["sources"])
        self.assertFalse(self.jobs)

    def test_magnet_metadata(self):
        self.feed = self.feed.replace(b"https://north.invalid/one.torrent", b"magnet:?xt=urn:btih:"+self.digest.encode())
        result = self.make_request(title="Polar Day S01E03")
        self.assertIn("/api/v2/torrents/saveMetadata", self.calls)
        self.assertEqual(result["state"], "transferring")

    def test_magnet_mismatch(self):
        self.feed = self.feed.replace(b"https://north.invalid/one.torrent", b"magnet:?xt=urn:btih:"+b"0"*40)
        result = self.make_request(title="Polar Day S01E03")
        self.assertEqual(result["state"], "review")
        self.assertFalse(self.jobs)

    def test_retry_after_lost_response(self):
        self.error = "/api/v2/torrents/start"
        result = self.make_request(title="Polar Day S01E03")
        self.assertEqual(result["state"], "review")
        self.request("/api/retry_request", dict(id=result["id"]), status=409)
        self.assertEqual(len(self.jobs), 1)

    def choose(self):
        row = self.request("/api/search", dict(query="Polar Day"))[0]
        result = self.request("/api/check", dict(id=row["id"]))
        self.assertNotIn("/api/v2/torrents/add", self.calls)
        return dict(ticket=result["ticket"])

    def test_transfer(self):
        ticket = self.choose()
        self.request("/api/confirm", ticket)
        self.request("/api/confirm", ticket, status=409)
        self.assertIn(b'name="stopped"\r\n\r\ntrue', self.submission)
        self.assertIn(self.meta, self.submission)
        self.assertEqual(self.calls.count("/api/v2/torrents/start"), 1)
        self.assertEqual(self.request("/api/queue")["rows"][0]["title"], TITLE)
        job = self.app.store.all("jobs")[self.digest]
        folder = self.app.incoming / job["tag"]
        self.jobs[0].update(progress=1, state="moving")
        self.app.verify_one(self.digest, job, self.jobs)
        self.assertEqual(self.app.store.all("jobs")[self.digest]["state"], "Transferring")
        folder.mkdir()
        (folder / NAME).write_bytes(self.clip.read_bytes())
        self.jobs[0]["state"] = "stoppedUP"
        self.app.verify_one(self.digest, job, self.jobs)
        self.app.scan()
        self.assertEqual(len(self.app.library), 3)
        series = [e for e in self.app.library.values() if e["kind"] == "Series"]
        self.assertEqual({e["title"] for e in series}, {"Polar Day"})
        self.assertEqual({e["episode"] for e in series}, {"S01E01", "S01E03"})
        incoming = next(e["id"] for e in series if e["episode"] == "S01E03")
        self.request("/frame/" + incoming + "?at=0")
        (folder / "extra").touch()
        self.request("/frame/" + incoming + "?at=0", status=409)
        self.app.scan()
        self.assertEqual(len(self.app.library), 2)

    def test_existing(self):
        self.jobs.append(dict(hash=self.digest))
        self.request("/api/confirm", self.choose(), status=409)
        self.assertNotIn("/api/v2/torrents/add", self.calls)

    def test_uncertain(self):
        self.error = "/api/v2/torrents/start"
        ticket = self.choose()
        self.request("/api/confirm", ticket, status=409)
        self.request("/api/confirm", ticket, status=409)
        self.assertEqual(self.calls.count("/api/v2/torrents/add"), 1)
        self.assertEqual(self.calls.count("/api/v2/torrents/start"), 1)
        self.assertIn("review", self.app.store.all("jobs")[self.digest]["state"])

    def test_running_client_job(self):
        self.extra = dict(state="downloading")
        self.request("/api/confirm", self.choose(), status=409)
        self.assertNotIn("/api/v2/torrents/start", self.calls)

    def test_invalid_completion(self):
        self.request("/api/confirm", self.choose())
        job = self.app.store.all("jobs")[self.digest]
        folder = self.app.incoming / job["tag"]
        folder.mkdir()
        (folder / NAME).write_bytes(b"x" * self.size)
        self.jobs[0]["progress"] = 1
        self.app.verify_one(self.digest, job, self.jobs)
        self.assertTrue(job["state"].startswith("Held"))
        self.assertIn("decoded", job["verificationError"])
        self.app.scan()
        self.assertEqual(len(self.app.library), 2)

    def test_mismatch(self):
        self.files[0]["priority"] = 0
        self.request("/api/confirm", self.choose(), status=409)
        self.assertNotIn("/api/v2/torrents/start", self.calls)

    def test_untrusted(self):
        self.request("/api/check", dict(id="unknown", url=self.url), status=409)
        self.error = "feed"
        self.request("/api/search", dict(query="Polar Day"), status=409)
        for change in [dict(files=[]), dict(attr=b"l"), dict(name=b"../x.mp4"), dict(pieces=b"x"),
                       dict(name=b"Polar.Day.S01E02.1080p.mp4"), dict(name=b"movie.exe.mp4"),
                       {"name.utf-8": b"another.mp4"}, {"meta version": 2}]:
            with self.assertRaises(Hold):
                manifest(torrent(self.size, **change), dict(title=TITLE, size=self.size))
        for data in [self.meta + b"x", self.meta[:-1], b"d1:ai1e1:ai2ee", b"magnet:"]:
            with self.assertRaises(Hold):
                manifest(data, dict(title=TITLE, size=self.size))
