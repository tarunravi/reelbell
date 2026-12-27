"""Seekable, bounded, on-demand HLS for a single paired player."""
from collections import OrderedDict
from contextlib import ExitStack
import math
import os
import re
import secrets
import tempfile
import threading
from concurrent.futures import Future
from urllib.parse import parse_qs

import media
from services import require

SECONDS = 6
LIMIT = 12 * 1024**2


class Playback:
    def __init__(self, entry, info, query):
        args = parse_qs(query, strict_parsing=True, keep_blank_values=True, max_num_fields=4)
        require(args.keys() <= {"start", "speed", "audio", "subtitle"}
                and all(len(v) == 1 for v in args.values()))
        self.start = float(args.get("start", ["0"])[0])
        self.speed = float(args.get("speed", ["1"])[0])
        require(0 <= self.start < info["duration"] <= 604800 and self.speed in (.75, 1, 1.25, 1.5, 2))
        self.audio = media.audio_index(info, args.get("audio"))
        self.subtitle = None
        if "subtitle" in args:
            value = args["subtitle"][0]
            require(re.fullmatch("[0-9]{1,4}", value)
                    and any(row["index"] == int(value) for row in info["subtitles"]))
            self.subtitle = int(value)
        self.info = info
        self.ident = entry["id"]
        with media.opened(entry) as f:
            self.fingerprint = media.fingerprint(os.fstat(f.fileno()))
        self.selection = (self.ident, self.fingerprint, self.start, self.speed, self.audio, self.subtitle)
        self.key = secrets.token_hex(16)
        self.duration = (info["duration"] - self.start) / self.speed
        self.count = math.ceil(self.duration / SECONDS)
        # Container padding can leave a tail shorter than one video frame.
        if self.count > 1 and self.duration - (self.count - 1) * SECONDS < .25:
            self.count -= 1
        self.cache = OrderedDict()
        self.lock = threading.Lock()
        self.pending = {}

    def length(self, number):
        return self.duration - number * SECONDS if number == self.count - 1 else SECONDS

    def playlist(self):
        lines = ["#EXTM3U", "#EXT-X-VERSION:3", "#EXT-X-PLAYLIST-TYPE:VOD",
                 f"#EXT-X-TARGETDURATION:{SECONDS}", "#EXT-X-MEDIA-SEQUENCE:0",
                 "#EXT-X-INDEPENDENT-SEGMENTS"]
        for i in range(self.count):
            lines.extend([f"#EXTINF:{self.length(i):.6f},", f"/tv/segment/{self.key}/{i}.ts"])
        return ("\n".join(lines) + "\n#EXT-X-ENDLIST\n").encode()

    def segment(self, entry, number):
        require(0 <= number < self.count)
        with media.opened(entry) as f:
            require(media.fingerprint(os.fstat(f.fileno())) == self.fingerprint)
            with self.lock:
                if number in self.cache:
                    self.cache.move_to_end(number)
                    return self.cache[number]
                owner = number not in self.pending
                result = self.pending.setdefault(number, Future())
            if not owner:
                return result.result()
            try:
                require(media.SLOTS.acquire(timeout=20), "Player busy")
                try:
                    data = self.encode(entry, f, number)
                finally:
                    media.SLOTS.release()
                with self.lock:
                    self.cache[number] = data
                    if len(self.cache) > 3:
                        self.cache.popitem(last=False)
                result.set_result(data)
                return data
            except Exception as error:
                result.set_exception(error)
                raise
            finally:
                with self.lock:
                    self.pending.pop(number, None)

    def encode(self, entry, f, number):
        offset = number * SECONDS
        start = self.start + offset * self.speed
        length = self.length(number)
        filters = []
        with ExitStack() as stack:
            if self.subtitle is not None:
                # Render only extracted text. Never let libass open the source
                # container or load its attached fonts. Use source-clock cues.
                at = int(start // 60) * 60
                cues = {}
                for window in (at, at + 60):
                    if window >= min(start + length * self.speed, self.info["duration"]):
                        break
                    data = media.captions(entry, self.info, f"track={self.subtitle}&at={window}")
                    for cue in data.strip().split(b"\n\n")[1:]:
                        cues[cue] = None
                if cues:
                    file = stack.enter_context(tempfile.NamedTemporaryFile(suffix=".vtt", dir="/tmp"))
                    file.write(b"WEBVTT\n\n" + b"\n\n".join(cues) + b"\n")
                    file.flush()
                    filters.extend([f"setpts=PTS+{start}/TB", f"subtitles={file.name}",
                                    f"setpts=PTS-{start}/TB"])
            filters.extend([f"setpts=PTS/{self.speed}", "fps=30",
                            "scale=w='min(1920,iw)':h='min(1080,ih)':force_original_aspect_ratio=decrease:"
                            "force_divisible_by=2", "format=yuv420p"])
            cmd = ["ffmpeg", "-nostdin", "-filter_threads", "2", *media.source(f, start),
                   "-map", "0:v:0", "-map_metadata", "-1", "-map_chapters", "-1"]
            if self.audio is not None:
                cmd += ["-map", f"0:a:{self.audio}", "-af", f"atempo={self.speed}",
                        "-ac", "2", "-ar", "48000", "-c:a", "aac", "-b:a", "160k"]
            # Leave one second of timestamp headroom for AAC priming. Keep
            # consecutive transport streams on the same presentation clock.
            cmd += ["-vf", ",".join(filters), "-c:v", "libx264", "-preset", "veryfast",
                    "-threads", "3", "-bf", "0", "-crf", "21", "-maxrate", "6M", "-bufsize", "6M",
                    "-t", str(length), "-output_ts_offset", str(1 + offset), "-muxdelay", "0",
                    "-mpegts_flags", "+initial_discontinuity", "-fs", str(LIMIT), "-f", "mpegts", "pipe:1"]
            data = media.run(f, cmd, 40)
            require(data.startswith(b"G") and len(data) < LIMIT)
            return data

class PhoneSessions:
    """Share only identical file fingerprints and track selections on this server."""
    def __init__(self):
        self.lock = threading.Lock()
        self.players = OrderedDict()

    def get(self, entry, info, query):
        candidate = Playback(entry, info, query)
        key = (candidate.ident, tuple(candidate.fingerprint), *candidate.selection[2:])
        with self.lock:
            player = self.players.pop(key, candidate)
            self.players[key] = player
            if len(self.players) > 3:
                self.players.popitem(last=False)
            return player
