from collections import OrderedDict
import json
import os
import re
import stat
import subprocess
import threading
from pathlib import Path

from services import key, label, require

SLOTS = threading.BoundedSemaphore(2)
ART = threading.BoundedSemaphore(2)
PREVIEW = threading.Lock()
CAPTIONS = threading.Lock()
CAPTION_CACHE = OrderedDict()
CAPTION_LIMIT = 2 * 1024 * 1024
TEXT_CODECS = {"subrip", "ass", "ssa", "mov_text", "webvtt", "text"}
LANGUAGES = {
    "eng": "English", "jpn": "Japanese", "kor": "Korean", "chi": "Chinese", "zho": "Chinese",
    "spa": "Spanish", "fra": "French", "fre": "French", "ger": "German", "deu": "German",
    "ita": "Italian", "por": "Portuguese", "rus": "Russian", "hin": "Hindi", "tam": "Tamil",
    "tel": "Telugu", "ara": "Arabic", "tha": "Thai", "ind": "Indonesian", "vie": "Vietnamese",
    "tur": "Turkish", "dut": "Dutch", "nld": "Dutch", "pol": "Polish", "swe": "Swedish",
}
EP = re.compile(r"\bS(\d{1,3})E(\d{1,4})\b", re.I)


def scan(root):
    library = {}
    for folder, kind in [("movies", "Movie"), ("tv", "Series")]:
        base = root / folder
        if base.is_symlink():
            continue
        for path, dirs, files in os.walk(base):
            dirs[:] = [d for d in dirs if not d.startswith(".")]
            for filename in files:
                p = Path(path, filename)
                if p.suffix.lower() not in {".mp4", ".mkv", ".m4v", ".webm", ".avi", ".mov", ".ts"}:
                    continue
                if filename.startswith(".") or re.search(r"\bsample\b", p.stem, re.I):
                    continue
                try:
                    st = p.lstat()
                except OSError:
                    continue
                if not stat.S_ISREG(st.st_mode) or not st.st_size:
                    continue
                rel = p.relative_to(base)
                text = p.stem.replace(".", " ").replace("_", " ")
                episode = EP.search(text)
                raw = rel.parts[0] if len(rel.parts) > 1 else text
                title = re.split(r"(?i)\s*[({\[]|\b(?:19\d\d|20\d\d|S\d+E\d+|\d{3,4}p|bluray|web-dl)\b",
                                 raw.replace(".", " ").replace("_", " "))[0].strip(" -") or raw
                year = re.search(r"\b(19\d\d|20\d\d)\b", raw)
                ident = key((folder, str(rel)))
                library[ident] = dict(id=ident, path=p, kind=kind, title=label(title),
                                      episode=episode[0].upper() if episode else "",
                                      year=year[1] if year else "", mtime=int(st.st_mtime),
                                      size=st.st_size, folder=rel.parts[0])
    return library


def opened(entry):
    path = entry["path"]
    if "incoming" in entry:
        directory = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            require(os.listdir(directory) == [path.name], "Staging contents changed")
            fd = os.open(path.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
        finally:
            os.close(directory)
    else:
        require(path.resolve() == path, "Media location changed")
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    f = os.fdopen(fd, "rb")
    s = os.fstat(fd)
    if os.readlink(f"/proc/self/fd/{fd}") != str(path) or not stat.S_ISREG(s.st_mode) or s.st_size != entry["size"] or (
            "incoming" in entry and (s.st_nlink != 1 or fingerprint(s) != entry["incoming"])):
        f.close()
        raise ValueError
    return f


def fingerprint(s):
    return [s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns, s.st_ctime_ns]


def source(f, start=0):
    return ["-v", "error", "-protocol_whitelist", "file", "-format_whitelist",
            "mov,matroska,avi,mpegts", "-threads", "2",
            *(["-ss", str(start)] if start else []), "-i", f"/proc/self/fd/{f.fileno()}"]


def run(f, cmd, timeout):
    result = subprocess.run(cmd, pass_fds=(f.fileno(),), capture_output=True,
                            stdin=subprocess.DEVNULL, timeout=timeout, check=True)
    require(not result.stderr, "Media could not be verified")
    return result.stdout


def tracks(streams, kind):
    rows = []
    for i, stream in enumerate(s for s in streams if s["codec_type"] == kind):
        if kind == "subtitle" and stream.get("codec_name") not in TEXT_CODECS:
            continue
        tags = stream.get("tags", {})
        language = tags.get("language", "und").lower()
        if not re.fullmatch(r"[a-z]{2,3}", language):
            language = "und"
        name = LANGUAGES.get(language, language.upper() if language != "und" else f"Track {i+1}")
        disposition = stream.get("disposition", {})
        flags = []
        if kind == "audio":
            channels = stream.get("channels")
            if channels:
                flags.append({1: "Mono", 2: "Stereo"}.get(channels, f"{channels} channels"))
        if disposition.get("comment"):
            flags.append("Commentary")
        if disposition.get("forced"):
            flags.append("Forced")
        if disposition.get("hearing_impaired"):
            flags.append("SDH")
        if disposition.get("visual_impaired"):
            flags.append("Description")
        # Never send arbitrary embedded titles to the browser.
        if kind == "subtitle" and re.search(r"\bsigns?\b", tags.get("title", ""), re.I):
            flags.append("Signs")
        rows.append(dict(index=i, language=language, label=" · ".join([name, *flags]),
                         default=bool(disposition.get("default"))))
    labels = [row["label"] for row in rows]
    for row in rows:
        if labels.count(row["label"]) > 1:
            row["label"] += f" · {row['index'] + 1}"
    return rows


def audio_index(info, values):
    if values is None:
        return info.get("defaultAudio")
    require(len(values) == 1 and re.fullmatch(r"[0-9]{1,4}", values[0])
            and int(values[0]) < len(info["audio"]), "Audio track unavailable")
    return int(values[0])


def captions(entry, info, query):
    match = re.fullmatch(r"track=([0-9]{1,4})(?:&at=([0-9]{1,6}))?", query)
    require(match and any(s["index"] == int(match[1]) for s in info["subtitles"]), "Subtitle track unavailable")
    index = int(match[1])
    at = int(match[2] or 0)
    window = 60
    require(at < info["duration"] and at % window == 0, "Invalid caption window")
    # Read ahead by one short window, preserving file timestamps and overlapping
    # the seek so the player can retain a cue spanning the window boundary.
    start = max(0, at - 10)
    with opened(entry) as f:
        cache_key = (*fingerprint(os.fstat(f.fileno())), index, at)
        require(CAPTIONS.acquire(timeout=2), "Captions busy. Try again.")
        try:
            if cache_key in CAPTION_CACHE:
                CAPTION_CACHE.move_to_end(cache_key)
                return CAPTION_CACHE[cache_key]
            data = run(f, ["ffmpeg", "-nostdin", "-copyts", "-start_at_zero",
                           "-t", str(at + window - start + 5), *source(f, start), "-to", str(at + window),
                           "-map", f"0:s:{index}",
                           "-fs", str(CAPTION_LIMIT), "-f", "webvtt", "pipe:1"], 30)
            require(data.startswith(b"WEBVTT") and len(data) < CAPTION_LIMIT,
                    "Subtitle track unavailable")
            CAPTION_CACHE[cache_key] = data
            if len(CAPTION_CACHE) > 8:
                CAPTION_CACHE.popitem(last=False)
            return data
        finally:
            CAPTIONS.release()


def ignored_fonts(streams):
    # Some Matroska files bundle subtitle fonts. Never extract, load or serve
    # these blobs. Only text cues are mapped into WebVTT for browser rendering.
    fonts = [s for s in streams if s["codec_type"] == "attachment"]
    require(len(fonts) <= 32, "Too many attachments")
    total = 0
    for font in fonts:
        tags = font.get("tags", {})
        size = font.get("extradata_size", 0)
        require(tags.get("mimetype", "").lower() in {"font/ttf", "font/otf", "application/x-truetype-font",
                "application/vnd.ms-opentype", "application/x-font-ttf", "application/x-font-otf"}
                and re.fullmatch(r"[^/\\\x00-\x1f]{1,220}\.(ttf|otf)", tags.get("filename", ""), re.I)
                and isinstance(size, int) and 0 < size <= 8 * 1024**2, "Unsupported attachment")
        total += size
    require(total <= 16 * 1024**2, "Embedded fonts too large")
    return len(fonts)


def inspect(entry, verify=False):
    with opened(entry) as f:
        report = json.loads(run(f, ["ffprobe", *source(f), "-show_entries",
                                    "format=format_name,duration:stream=codec_type,codec_name,pix_fmt,channels,width,height,extradata_size:"
                                    "stream_tags=language,title,filename,mimetype:stream_disposition=default,forced,comment,attached_pic,"
                                    "hearing_impaired,visual_impaired",
                                    "-of", "json"], 30))
        family = report["format"]["format_name"].split(",")[0]
        seconds = float(report["format"]["duration"])
        streams = report["streams"]
        video = next(s for s in streams if s["codec_type"] == "video")
        audio = [s["codec_name"] for s in streams if s["codec_type"] == "audio"]
        copy = video["codec_name"] == "h264" and video.get("pix_fmt") == "yuv420p"
        if verify:
            subtitles = [s for s in streams if s["codec_type"] == "subtitle"]
            fonts = ignored_fonts(streams) if family == 'matroska' else 0
            require(family == {".mp4": "mov", ".mkv": "matroska"}.get(entry["path"].suffix.lower())
                    and 0 < seconds <= 43200
                    and video["codec_name"] in {"h264", "hevc"}
                    and video.get("pix_fmt") in {"yuv420p", "yuv420p10le"}
                    and 0 < video["width"] <= 4096 and 0 < video["height"] <= 2160
                    and not video.get("disposition", {}).get("attached_pic")
                    and 1 <= len(audio) <= 8 and set(audio) <= {"aac", "ac3", "eac3", "opus", "flac"}
                    and all(1 <= s["channels"] <= 8 for s in streams if s["codec_type"] == "audio")
                    and len(subtitles) <= 16 and all(s["codec_name"] in TEXT_CODECS for s in subtitles)
                    and len(streams) == 1 + len(audio) + len(subtitles) + fonts, "Unexpected streams")
            run(f, ["ffmpeg", "-xerror", "-abort_on", "empty_output+empty_output_stream",
                    *source(f), "-map", "0:v:0", "-map", "0:a", "-map", "0:s?",
                    "-c:s", "webvtt", "-f", "null", "-"], 7200)
            require(fingerprint(os.fstat(f.fileno())) == entry["incoming"], "File changed")
        sounds = tracks(streams, "audio")
        default = next((s["index"] for s in sounds if s["default"]), 0 if sounds else None)
        return dict(duration=seconds, width=video.get('width'), height=video.get('height'),
                    copy=copy, audio=sounds, defaultAudio=default,
                    subtitles=tracks(streams, "subtitle"),
                    direct=family == "mov" and copy and audio in ([], ["aac"]))


def stream(f, start, copy, audio=None, height=None, subtitle=None):
    # Small fragments and a short lookahead get the first frames to the viewer
    # promptly without disabling B-frames or raising the stream bitrate sharply.
    if isinstance(f, str):
        require(re.fullmatch(r"http://127[.]0[.]0[.]1:[0-9]+/[a-f0-9]{48}", f), "Invalid encoder input")
        inputs = ["-v", "error", "-protocol_whitelist", "http,tcp", "-format_whitelist", "mov",
                  "-f", "mov", "-threads", "2", "-ss", str(start), "-i", f]
    else:
        inputs = source(f, start)
    cmd = ["ffmpeg", "-nostdin", "-filter_threads", "2", *inputs, "-map", "0:v:0",
           "-map", "0:a:0?" if audio is None else f"0:a:{audio}"]
    if subtitle is not None:
        cmd += ["-map", f"0:s:{subtitle}", "-c:s", "mov_text", "-metadata:s:s:0", "language=eng",
                "-disposition:s:0", "default"]
    scale = "scale=w='min(1920,iw)':h=-2"
    if height:
        require(height in (360, 480, 720, 1080), "Invalid video height.")
        scale = (f"scale=w='min(1920,iw)':h='min({height},ih)':"
                 "force_original_aspect_ratio=decrease:force_divisible_by=2")
    cmd += (["-c:v", "copy"] if copy and not height else
            ["-vf", scale + ",format=yuv420p", "-c:v", "libx264",
             "-preset", "veryfast", "-threads", "3", "-rc-lookahead", "3", "-crf", "21", "-g", "48"])
    return subprocess.Popen(cmd + ["-c:a", "aac", "-ac", "2", "-movflags",
                            "frag_keyframe+empty_moov+default_base_moof", "-frag_duration",
                            "400000", "-flush_packets", "1", "-f", "mp4", "pipe:1"], pass_fds=() if isinstance(f, str) else (f.fileno(),),
                            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)


def frame(entry, at):
    with opened(entry) as f:
        data = run(f, ["ffmpeg", "-nostdin", *source(f, at), "-map", "0:V:0", "-frames:v", "1",
                       "-filter_threads", "1", "-vf",
                       "scale=256:144:force_original_aspect_ratio=decrease:force_divisible_by=2",
                       "-pix_fmt", "yuvj420p", "-threads", "1", "-f", "image2pipe", "-c:v", "mjpeg", "-"], 4)
        require(data, "Preview unavailable")
        return data


def still(entry, wide):
    with opened(entry) as f:
        for offset in [60, 0]:
            data = run(f, ["ffmpeg", *source(f, offset), "-an", "-frames:v", "1",
                           "-vf", "scale=1280:-2" if wide else "scale=-2:540",
                           "-pix_fmt", "yuvj420p", "-threads", "1", "-f", "image2pipe", "-c:v", "mjpeg", "-"], 15)
            if data:
                return data
    raise ValueError
