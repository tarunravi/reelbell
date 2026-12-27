from concurrent.futures import ThreadPoolExecutor
import tempfile
import time
import unittest
from unittest.mock import patch
import tv_hls


class PhoneTest(unittest.TestCase):
    def test_repeat_and_concurrent_segments(self):
        with tempfile.NamedTemporaryFile() as f, \
                patch("media.opened", side_effect=lambda entry: open(f.name, "rb")), \
                patch("media.audio_index", return_value=0):
            entry = {"id": "movie"}
            sessions = tv_hls.PhoneSessions()
            def get(query=""):
                return sessions.get(entry, {"duration": 45}, query)
            player = get()
            self.assertIs(player, get())
            self.assertIsNot(player, get("start=2"))
            with patch.object(player, "encode", side_effect=lambda *args: time.sleep(.04) or b"video") as encode:
                with ThreadPoolExecutor(max_workers=4) as pool:
                    self.assertEqual(list(pool.map(lambda _: get().segment(entry, 1), range(4))), [b"video"] * 4)
                self.assertEqual(get().segment(entry, 1), b"video")
                encode.assert_called_once()
            f.write(b"changed")
            f.flush()
            self.assertIsNot(player, get())
