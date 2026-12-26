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

from manifest import manifest
from reelbell import Reelbell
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
        if not path.startswith("/api/v2/") and self.headers.get("X-Api-Key") != "private-value":
            self.send_error(403)
            return
        link = test.url + "/7/download?link=selection&apikey=private-value"
        responses = {
            "/api/v1/indexer": [dict(name="North", id=7, enable=True, protocol="torrent"),
                                dict(name="Other", id=8, enable=False, protocol="torrent")],
            "/api/v1/search": [dict(indexerId=7, protocol="torrent", title=TITLE, size=test.size,
                                    downloadUrl=link, seeders=5)],
            "/7/api": (f"<rss><channel><item><title>{TITLE}</title><size>{test.size}</size>"
                       f"<link><![CDATA[{link}]]></link></item></channel></rss>").encode(),
            "/7/download": test.meta,
            "/api/v2/auth/login": b"Ok.",
            "/api/v2/app/version": b"v5.1.0",
            "/api/v2/torrents/info": test.jobs,
            "/api/v2/torrents/files": test.files,
            "/api/v2/torrents/start": b"",
            "/api/v3/movie": [dict(id=1, path="/private/Solstice", title="Solstice", year=2025,
                                  hasFile=True, monitored=True, overview="The last day of summer.")],
            "/api/v3/qualityprofile": [dict(name="HD")],
            "/api/v3/indexer": [dict(name="Cinema", enableRss=True, fields=["private-value"])],
            "/api/v3/system/status": dict(version="6.0", appData="/private"),
        }
        if path == "/api/v2/torrents/add":
            test.submission = body
            tag = re.search(rb"reelbell-[a-f0-9]{32}", body)[0].decode()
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
                   QBIT_SAVE_PATH="/private", QBIT_URL=self.url, QBIT_TRUST_LOOPBACK="0", RADARR_URL=self.url,
                   PROWLARR_URL=self.url, SONARR_URL="")
        for field in ["PROWLARR_API_KEY", "RADARR_API_KEY", "QBIT_USERNAME", "QBIT_PASSWORD"]:
            env[field + "_FILE"] = str(secret)
        config = patch.dict(os.environ, env)
        config.start()
        self.addCleanup(config.stop)
        self.app = self.server.app = Reelbell()
        self.addCleanup(self.app.store.db.close)
        self.mock.test = self
        self.app.scan()
        self.error = None
        self.jobs, self.calls, self.extra = [], [], {}
        self.files = [dict(index=0, name=NAME, priority=1, size=self.size, progress=0)]
        self.movie = next(i for i, e in self.app.library.items() if e["kind"] == "Movie")

    def request(self, path, data=None, status=200, **headers):
        conn = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=10)
        if data is not None:
            headers = {"Origin": "http://localhost:19248", "X-Reelbell": self.app.token,
                       "Content-Type": "application/json", **headers}
        conn.request("POST" if data is not None else "GET", path, json.dumps(data) if data is not None else None,
                     {"Host": "localhost:19248", **headers})
        response = conn.getresponse()
        payload = response.read()
        conn.close()
        self.assertEqual(response.status, status, payload[:300])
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

    def test_origin_and_csrf(self):
        self.request("/api/home", status=403, Host="other.invalid")
        self.request("/api/home", status=403, **{"Sec-Fetch-Site": "cross-site"})
        self.request("/api/scan", {}, status=403, Origin="http://other.invalid")
        self.request("/api/scan", {}, status=403, **{"X-Reelbell": ""})
        self.request("/api/scan", {})
        self.request("/../server.py", status=404)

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
            self.assertIn(b"moof", output)
            subprocess.run(["ffmpeg", "-v", "error", "-xerror", "-i", "-", "-f", "null", "-"],
                           input=output, check=True)
        self.request("/api/progress", dict(id=tv, position=1, duration=2, done=False))
        self.request("/api/save", dict(id=tv, saved=True))
        other = Reelbell()
        self.assertIn(tv, other.home()["saved"])
        self.assertEqual(other.home()["history"][tv]["position"], 1)
        other.store.db.close()

    def test_hevc(self):
        filename = self.root / "movies/Conversion.mkv"
        self.addCleanup(filename.unlink, missing_ok=True)
        subprocess.run(["ffmpeg", "-v", "error", "-i", self.clip, "-c:v", "libx265",
                        "-x265-params", "pools=none:frame-threads=1:log-level=error", "-c:a", "copy",
                        filename], check=True)
        self.app.scan()
        ident = next(i for i, e in self.app.library.items() if e["path"] == filename)
        self.assertFalse(self.request("/api/probe/"+ident)["copy"])
        output = self.request("/stream/"+ident)
        self.assertIn(b"avc1", output)
        subprocess.run(["ffmpeg", "-v", "error", "-xerror", "-i", "-", "-f", "null", "-"],
                       input=output, check=True)

    def test_catalog(self):
        self.app.sync_arr("RADARR")
        self.app.scan()
        home = self.request("/api/home")
        self.assertEqual(home["services"]["RADARR"]["profiles"], ["HD"])
        self.assertEqual(self.request("/api/catalog")["RADARR"][0]["title"], "Solstice")

    def test_enclosure_and_bad_item(self):
        body = (f'<rss><channel><item><title>Invalid</title><size>?</size></item>'
                f'<item><title>{TITLE}</title><link>{self.url}/7/download?link=abc</link>'
                f'<enclosure length="{self.size}"/></item></channel></rss>').encode()
        with patch.object(self.app.prowl, "call", return_value=body):
            rows = self.app.prowl.feed(7, "North")
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["size"], self.size)
        self.assertEqual(rows[0]["route"], "/7/download?link=abc")

    def test_upstream_pause_keeps_good_snapshot_and_resumes(self):
        self.app.poll(7, "North", dict(due=0))
        prev = self.app.store.all("feeds")["7"]
        status = [{"indexerId": 7, "disabledTill": "2099-12-25T20:00:00Z"}, {"disabledTill": None}]
        with patch.object(self.app.prowl, "call", return_value=status):
            until = self.app.prowl.cooldowns()[7]
        self.calls.clear()
        self.app.poll(7, "North", dict(prev, due=None, failures=4), until)
        paused = self.app.store.all("feeds")["7"]
        self.assertEqual(paused["rows"], prev["rows"])
        self.assertEqual(paused["due"], until)
        self.request("/api/retry", dict(id="7"), status=409)
        self.assertEqual(self.calls, [])
        with patch("reelbell.now", return_value=until + 1):
            self.app.poll(7, "North", paused)
        recovered = self.app.store.all("feeds")["7"]
        self.assertEqual(self.calls, ["/7/api"])
        self.assertNotIn("pausedUntil", recovered)
        self.assertEqual(recovered["failures"], 0)

    def test_feed(self):
        self.app.poll(7, "North", dict(due=0))
        self.request("/api/follow", dict(title="Polar Day", season=1, after=2))
        self.assertTrue(self.request("/api/home")["recent"][0]["following"])
        self.error = "/7/api"
        for count in range(1, 5):
            prev = self.app.store.all("feeds")["7"]
            self.app.poll(7, "North", dict(prev, due=0))
            new = self.app.store.all("feeds")["7"]
            self.assertEqual(new["failures"], count)
            self.assertEqual(len(new["rows"]), 1)
        self.assertIsNone(new["due"])
        self.request("/api/retry", dict(id="7"))
        self.assertEqual(self.app.store.all("feeds")["7"]["due"], 0)
        self.assertFalse(self.jobs)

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
        (folder / "extra").touch()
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
        self.app.scan()
        self.assertEqual(len(self.app.library), 2)

    def test_mismatch(self):
        self.files[0]["priority"] = 0
        self.request("/api/confirm", self.choose(), status=409)
        self.assertNotIn("/api/v2/torrents/start", self.calls)

    def test_untrusted(self):
        p = self.app.prowl
        for link in ["magnet:?xt=abc", "https://other.invalid/7/download", self.url+"/7/other"]:
            self.assertFalse(p.release(7, "North", TITLE, 1, link, 0)["route"])
        self.request("/api/check", dict(id="unknown", url=self.url), status=409)
        self.error = "/api/v1/search"
        self.request("/api/search", dict(query="Polar Day"), status=502)
        for change in [dict(files=[]), dict(attr=b"l"), dict(name=b"../x.mp4"), dict(pieces=b"x"),
                       dict(name=b"Polar.Day.S01E02.1080p.mp4"), dict(name=b"movie.exe.mp4"),
                       {"name.utf-8": b"another.mp4"}, {"meta version": 2}]:
            with self.assertRaises(Hold):
                manifest(torrent(self.size, **change), dict(title=TITLE, size=self.size))
        for data in [self.meta + b"x", self.meta[:-1], b"d1:ai1e1:ai2ee", b"magnet:"]:
            with self.assertRaises(Hold):
                manifest(data, dict(title=TITLE, size=self.size))
