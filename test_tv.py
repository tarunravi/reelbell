import http.client
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import threading
import unittest
from unittest.mock import patch

from cuehouse import Cuehouse, Store
import media
from services import Hold
import tv


class Television(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.tmp.cleanup)
        cls.root = Path(cls.tmp.name).resolve()
        movies = cls.root / "movies"
        movies.mkdir()
        sub = cls.root / "sample.srt"
        sub.write_text("1\n00:00:02,000 --> 00:00:06,000\nHELLO TV\n")
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=black:s=320x180:r=24:d=12",
                        "-f", "lavfi", "-i", "sine=d=12", "-i", str(sub), "-c:v", "libx264",
                        "-threads", "1", "-c:a", "aac", "-c:s", "srt", str(movies / "Test.2024.mkv")],
                       check=True)

    def setUp(self):
        app = self.app = Cuehouse.__new__(Cuehouse)
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        app.data = Path(temp.name)
        app.store = Store(app.data)
        self.addCleanup(app.store.db.close)
        app.library = media.scan(self.root)
        self.ident, self.entry = next(iter(app.library.items()))
        self.g = tv.Gateway(app)
        server = tv.Listener(("127.0.0.1", 0), self.g)
        self.server = server
        self.addCleanup(server.server_close)
        threading.Thread(target=server.serve_forever, args=(.02,), daemon=True).start()
        self.addCleanup(server.shutdown)
        self.auth = {}

    def request(self, path, body=None, status=200, method=None, **headers):
        conn = http.client.HTTPConnection(*self.server.server_address, timeout=45)
        try:
            conn.request(method or ("GET" if body is None else "POST"), path,
                         json.dumps(body) if body is not None else None,
                         {"Content-Type": "application/json", **self.auth, **headers})
            response = conn.getresponse()
            data = response.read()
            self.assertEqual(response.status, status, (path, data[:100]))
            self.assertIsNone(response.getheader("Access-Control-Allow-Origin"))
            return json.loads(data) if response.getheader("Content-Type") == "application/json" else data
        finally:
            conn.close()

    def pair(self):
        code = self.g.action("tv_code", {})["code"]
        self.assertRegex(code, r"^[0-9]{8}$")
        token = self.request("/tv/pair", {"code": code, "name": "Roku"})["token"]
        self.auth = {"Authorization": "Bearer " + token}
        self.assertNotIn(token, str(self.app.store.all("tv")))
        self.request("/tv/pair", {"code": code}, 403)
        return token

    def test_listener(self):
        with patch.dict(os.environ, CUEHOUSE_TV_HOST=""):
            self.assertFalse(tv.start(self.app).action("tv_status", {})["enabled"])
        for ip in ("0.0.0.0", "127.0.0.1", "8.8.8.8", "::1", "169.254.1.1", "localhost"):
            with patch.dict(os.environ, CUEHOUSE_TV_HOST=ip), self.assertRaises((Hold, ValueError)):
                tv.start(self.app)
        self.assertFalse(self.server.verify_request(None, ("203.0.113.1", 1)))
        self.assertTrue(self.server.verify_request(None, ("192.168.1.20", 1)))
        self.request("/tv/home", status=401)
        self.pair()
        for key in ("Origin", "Host", "Sec-Fetch-Site", "Referer", "Forwarded"):
            self.request("/tv/home", status=403, **{key: "invalid"})
        self.request("/api/tv_code", {}, 403)
        self.request("/tv/tv_code", {}, 404)
        self.request("/tv/home", status=501, method="OPTIONS")

    def test_pairing(self):
        code = self.g.action("tv_code", {})["code"]
        self.g.deadline = 0
        self.request("/tv/pair", {"code": code}, 403)
        code = self.g.action("tv_code", {})["code"]
        for _ in range(5):
            self.request("/tv/pair", {"code": "invalid"}, 403)
        self.request("/tv/pair", {"code": code}, 403)
        old = self.pair()
        self.server.gateway = self.g = tv.Gateway(self.app)
        self.g.url = "http://" + self.server.host
        self.request("/tv/home")
        self.pair()
        self.request("/tv/home", status=401, Authorization="Bearer " + old)
        self.g.action("tv_revoke", {})
        self.request("/tv/home", status=401)
        self.assertFalse(self.app.store.all("tv"))

    def test_rate_limit(self):
        for _ in range(12):
            self.request("/tv/pair", {}, 403)
        self.request("/tv/pair", {}, 429)

    def test_library(self):
        self.pair()
        self.entry["route"] = "private"
        self.app.store.put("history", "hidden", {})
        self.request("/tv/progress", dict(id=self.ident, position=1, duration=12, done=False))
        self.request("/tv/save", dict(id=self.ident))
        home = self.request("/tv/home")
        self.assertEqual(home["saved"], {self.ident: True})
        self.assertEqual(home["history"], {self.ident: dict(position=1, duration=12, done=False)})
        self.assertFalse({"route", "path", "folder", "size"} & home["library"][0].keys())
        self.assertFalse(self.request("/tv/save", dict(id=self.ident))["saved"])
        self.request("/tv/save", dict(id="hidden"), 400)
        self.assertTrue(self.request("/tv/image/" + self.ident).startswith(b"\xff\xd8"))
        self.assertEqual(self.request("/tv/probe/" + self.ident), media.inspect(self.entry))

    def test_continuous_decode(self):
        self.pair()
        play = "/tv/play/" + self.ident
        playlist = self.request(play).decode()
        paths = [line for line in playlist.splitlines() if line.startswith("/")]
        self.assertEqual(len(paths), 2)
        self.request(play, method="HEAD")
        data = b"".join(self.request(path) for path in paths)
        result = subprocess.run(["ffmpeg", "-v", "error", "-xerror", "-i", "pipe:0",
                                 "-map", "0:v", "-map", "0:a", "-f", "null", "-"],
                                input=data, capture_output=True, timeout=20)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_play(self):
        token = self.pair()
        play = "/tv/play/" + self.ident
        for bad in ("speed=3", "start=nan", "audio=5", "subtitle=-1", "audio=0&audio=1", "url=file"):
            self.request(play + "?" + bad, status=400)
        duration = media.inspect(self.entry)["duration"]
        for speed in (.75, 1, 1.25, 1.5, 2):
            playlist = self.request(f"{play}?start=1&speed={speed}&audio=0&subtitle=0").decode()
            self.assertNotIn(token, playlist)
            self.assertIn("#EXT-X-ENDLIST", playlist)
            lengths = [float(x) for x in re.findall(r"#EXTINF:([.0-9]+)", playlist)]
            self.assertAlmostEqual(sum(lengths), (duration - 1) / speed, places=5)
            paths = [line for line in playlist.splitlines() if line.startswith("/")]
            self.request(paths[0], status=401, Authorization="")
            for i, path in enumerate(paths):
                data = self.request(path)
                file = self.app.data / "segment.ts"
                file.write_bytes(data)
                streams = json.loads(subprocess.check_output(["ffprobe", "-v", "error", "-show_entries",
                    "stream=codec_name,start_time,duration", "-of", "json", str(file)]))["streams"]
                self.assertEqual([s["codec_name"] for s in streams], ["h264", "aac"])
                for stream in streams:
                    self.assertAlmostEqual(float(stream["start_time"]), 1 + 6*i, delta=.08)
                    self.assertAlmostEqual(float(stream["duration"]), lengths[i], delta=.15)
                if i == 0:
                    pixels = subprocess.check_output(["ffmpeg", "-v", "error", "-i", str(file),
                        "-ss", "2", "-frames:v", "1", "-pix_fmt", "gray", "-f", "rawvideo", "-"])
                    self.assertGreater(max(pixels), 100)
        self.entry["size"] += 1
        self.request(paths[0], status=400)
        self.g.action("tv_revoke", {})
        self.request(paths[0], status=401)
