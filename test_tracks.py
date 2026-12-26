"""Embedded audio and subtitle handling using generated, isolated media."""
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

import media
from services import Hold


class TrackTests(TestCase):
    @classmethod
    def setUpClass(cls):
        root = TemporaryDirectory()
        cls.addClassCleanup(root.cleanup)
        base = Path(root.name)
        text = base / "lines.srt"
        text.write_text("1\n00:00:00,200 --> 00:00:01,700\nA line of text\n")
        folder = base / "incoming"
        folder.mkdir()
        movie = folder / "episode.mkv"
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=s=160x120:r=24",
                        "-f", "lavfi", "-i", "anullsrc", "-f", "lavfi", "-i", "sine",
                        "-i", text, "-map", "0", "-map", "1", "-map", "2", "-map", "3", "-t", "2",
                        "-c:v", "libx265", "-x265-params", "pools=none:frame-threads=1:log-level=error",
                        "-threads", "2", "-c:a", "aac", "-c:s", "srt",
                        "-metadata:s:a:0", "language=jpn", "-metadata:s:a:1", "language=eng",
                        "-disposition:a:0", "0", "-disposition:a:1", "default",
                        "-metadata:s:s:0", "language=eng", movie], check=True)
        cls.entry = dict(path=movie, size=movie.stat().st_size, incoming=media.fingerprint(movie.stat()))

    def test_multiple_languages_and_hevc(self):
        info = media.inspect(self.entry, verify=True)
        self.assertFalse(info["direct"] or info["copy"])
        self.assertEqual([r["language"] for r in info["audio"]], ["jpn", "eng"])
        self.assertEqual(media.audio_index(info, None), 1)
        self.assertEqual(media.audio_index(info, ["0"]), 0)
        for values in (["0", "1"], ["2"], ["-1"], ["0:a"], ["x"]):
            with self.assertRaises(Hold):
                media.audio_index(info, values)
        for i in [0, 1]:
            with media.opened(self.entry) as handle, media.stream(handle, 0, False, i) as proc:
                blob = proc.communicate(timeout=8)[0]
            decoded = subprocess.check_output(["ffmpeg", "-v", "error", "-i", "-", "-vn",
                                               "-f", "s16le", "-"], input=blob)
            self.assertGreater(len(decoded), 4096)
            self.assertEqual(any(decoded), bool(i))

    def test_captions(self):
        info = media.inspect(self.entry)
        self.assertEqual(info["subtitles"][0]["label"], "English")
        data = media.captions(self.entry, info, "track=0")
        self.assertTrue(data.startswith(b"WEBVTT"))
        self.assertIn(b"A line of text", data)
        with patch("media.run") as run:
            self.assertEqual(media.captions(self.entry, info, "track=0"), data)
            for q in ("", "track=1", "track=0&track=0", "track=0:s", "track=-1", "track=0&at=60", "track=0&at=1"):
                with self.assertRaises(Hold):
                    media.captions(self.entry, info, q)
            with self.assertRaises(ValueError):
                media.captions(dict(self.entry, incoming=[]), info, "track=0")
            run.assert_not_called()

    def test_matroska_font_limits(self):
        font = dict(codec_type="attachment", tags={"mimetype":"font/ttf", "filename":"subtitle.otf"},
                    extradata_size=1024)
        self.assertEqual(media.ignored_fonts([font, font]), 2)
        for tags in ({"mimetype":"font/ttf","filename":"file.exe"},
                     {"mimetype":"font/ttf","filename":"../file.ttf"},
                     {"mimetype":"text/html","filename":"f.ttf"}):
            with self.assertRaises(Hold):
                media.ignored_fonts([dict(font, tags=tags)])
        with self.assertRaises(Hold):
            media.ignored_fonts([font]*33)
        with self.assertRaises(Hold):
            media.ignored_fonts([dict(font, extradata_size=8*1024**2)]*3)

    def test_unsupported_tracks(self):
        streams = [{"codec_type": "video", "codec_name": "hevc", "pix_fmt": "yuv420p10le",
                    "width": 1920, "height": 1080},
                   {"codec_type": "audio", "codec_name": "aac", "channels": 2}]
        for extra in [streams[0], {"codec_type": "attachment"}, {"codec_type": "data"},
                      {"codec_type": "audio", "codec_name": "unknown"},
                      {"codec_type": "subtitle", "codec_name": "hdmv_pgs_subtitle"}]:
            report = dict(format=dict(format_name="matroska", duration=2), streams=streams+[extra])
            with patch("media.run", return_value=json.dumps(report)) as run:
                with self.assertRaises(Hold):
                    media.inspect(self.entry, verify=True)
                run.assert_called_once()
        rows = media.tracks([{"codec_type": "subtitle", "codec_name": name}
                             for name in ["hdmv_pgs_subtitle", "ass"]], "subtitle")
        self.assertEqual([r["index"] for r in rows], [1])
