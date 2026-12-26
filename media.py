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


def inspect(entry, verify=False):
    with opened(entry) as f:
        report = json.loads(run(f, ["ffprobe", *source(f), "-show_entries",
                                    "format=format_name,duration:stream=codec_type,codec_name,pix_fmt",
                                    "-of", "json"], 30))
        family = report["format"]["format_name"].split(",")[0]
        seconds = float(report["format"]["duration"])
        streams = report["streams"]
        video = next(s for s in streams if s["codec_type"] == "video")
        audio = [s["codec_name"] for s in streams if s["codec_type"] == "audio"]
        copy = video["codec_name"] == "h264" and video.get("pix_fmt") == "yuv420p"
        if verify:
            require(family == ("mov" if entry["path"].suffix.lower() == ".mp4" else "matroska")
                    and copy and audio == ["aac"] and len(streams) == 2 and 0 < seconds <= 43200,
                    "Unexpected streams")
            run(f, ["ffmpeg", "-xerror", "-abort_on", "empty_output+empty_output_stream",
                    *source(f), "-map", "0:v:0", "-map", "0:a:0", "-f", "null", "-"], 7200)
            require(fingerprint(os.fstat(f.fileno())) == entry["incoming"], "File changed")
        return dict(duration=seconds, copy=copy,
                    direct=family == "mov" and copy and all(a == "aac" for a in audio))


def stream(f, start, copy):
    # Small fragments and a short lookahead get the first frames to the viewer
    # promptly without disabling B-frames or raising the stream bitrate sharply.
    cmd = ["ffmpeg", "-nostdin", "-filter_threads", "2", *source(f, start), "-map", "0:v:0", "-map", "0:a:0?"]
    cmd += (["-c:v", "copy"] if copy else
            ["-vf", "scale=w='min(1920,iw)':h=-2,format=yuv420p", "-c:v", "libx264",
             "-preset", "veryfast", "-threads", "3", "-rc-lookahead", "3", "-crf", "21", "-g", "48"])
    return subprocess.Popen(cmd + ["-c:a", "aac", "-ac", "2", "-movflags",
                            "frag_keyframe+empty_moov+default_base_moof", "-frag_duration",
                            "400000", "-flush_packets", "1", "-f", "mp4", "pipe:1"], pass_fds=(f.fileno(),),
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
