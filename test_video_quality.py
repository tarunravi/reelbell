"""Exercise the local playback route against disposable files, with no live services."""
import http.client
import json
import os
from pathlib import Path
import subprocess
import tempfile
import threading
import unittest
from unittest.mock import patch

from cuehouse import Cuehouse
from server import Server


class VideoQualityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        root = Path(tmp.name)
        (root / "movies").mkdir()
        for name, size in [("Full", "2048x1152"), ("Small", "640x360")]:
            subprocess.run([
                "ffmpeg", "-v", "error", "-f", "lavfi", "-i", f"color=navy:size={size}:rate=8",
                "-f", "lavfi", "-i", "anullsrc=channel_layout=stereo:sample_rate=48000",
                "-t", "1.5", "-c:v", "libx264", "-threads", "2", "-preset", "ultrafast",
                "-c:a", "aac", root / "movies" / f"{name}.mp4",
            ], check=True, timeout=15)
        with patch.dict(os.environ, MEDIA_ROOT=str(root), DATA_DIR=str(root / "state")):
            app = Cuehouse()
        cls.addClassCleanup(app.store.db.close)
        cls.addClassCleanup(app.pool.shutdown)
        app.scan()
        cls.files = {row["title"]: key for key, row in app.library.items()}
        cls.server = Server(("127.0.0.1", 0), app)
        cls.addClassCleanup(cls.server.server_close)
        threading.Thread(target=cls.server.serve_forever, kwargs={"poll_interval": .05}, daemon=True).start()
        cls.addClassCleanup(cls.server.shutdown)

    def request(self, query, name="Full", status=200):
        connection = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=15)
        try:
            connection.request("GET", "/stream/" + self.files[name] + query)
            with connection.getresponse() as response:
                data = response.read()
                self.assertEqual(response.status, status, data[:160])
                self.assertEqual(response.getheader("Content-Type"), "video/mp4" if status == 200 else "application/json")
                return data
        finally:
            connection.close()

    def dimensions(self, query):
        data = self.request(query)
        output = subprocess.run([
            "ffprobe", "-v", "error", "-show_entries", "stream=codec_type,codec_name,width,height,display_aspect_ratio",
            "-of", "json", "pipe:0",
        ], input=data, stdout=subprocess.PIPE, check=True, timeout=15)
        video, audio = json.loads(output.stdout)["streams"]
        self.assertEqual(video["codec_name"], "h264")
        self.assertEqual(audio["codec_name"], "aac")
        self.assertEqual(video["display_aspect_ratio"], "16:9")
        self.assertEqual(video["width"] % 2, 0)
        return video["width"], video["height"]

    def test_sizes_preserve_aspect_ratio_and_audio(self):
        for height in (360, 480, 720, 1080):
            with self.subTest(height=height):
                width, actual = self.dimensions(f"?start=0.25&audio=0&height={height}")
                self.assertEqual(actual, height)
                self.assertAlmostEqual(width, height * 16 / 9, delta=2)
        self.assertEqual(self.dimensions(""), (2048, 1152))

    def test_unavailable_sizes_never_start_encoder(self):
        with patch("media.stream") as encoder:
            for value in ("", "&height=360", "-1", "0", "444", "720p", "360&height=480", "720&height=720", "2160"):
                with self.subTest(value=value):
                    body = self.request("?height=" + value, status=409)
                    self.assertIn("height", json.loads(body)["error"])
            for height in (360, 480):
                body = self.request(f"?height={height}", name="Small", status=409)
                self.assertIn("smaller", json.loads(body)["error"])
            encoder.assert_not_called()
