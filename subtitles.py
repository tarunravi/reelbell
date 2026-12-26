"""Exact-ID English captions for online playback. Only validated timed text reaches a player."""
from concurrent.futures import ThreadPoolExecutor, TimeoutError
import html
import json
import re
import secrets
import threading
import time

import episode_guide
from requests_db import integer
from services import Hold, require
import stream_client

# One fixed, public index serves both exact IMDb lookups and individual WebVTT files.
# https://github.com/thesubtitledb/subtitledb-stremio documents both endpoints.
BASE = "https://api.thesubtitledb.org/integrations/stremio"
FILE = re.compile(re.escape(BASE) + r"/s/[1-9][0-9]{0,14}\.vtt")
IMDB = re.compile(r"tt[0-9]{7,10}")
LIMIT = 512 * 1024
STAMP = r"[0-9]{2}:[0-5][0-9]:[0-5][0-9]\.[0-9]{3}"
TIMING = re.compile(rf"({STAMP})[ \t]+-->[ \t]+({STAMP})")
_pool = ThreadPoolExecutor(max_workers=3, thread_name_prefix="subtitles")
_lock = threading.Lock()
_cache = {}
_pending = {}


def _selection(body):
    require(isinstance(body, dict) and not body.keys() - {"id", "episode", "season"}, "Check the title.")
    ident = body.get("id")
    require(type(ident) in (str, int) and re.fullmatch(r"(?:tt[0-9]{7,10}|[1-9][0-9]{0,8})", str(ident)),
            "Check the catalog ID.")
    if "season" not in body and "episode" not in body:
        return str(ident), None, None
    return (str(ident), integer(body.get("season"), 0, 999, "season"),
            integer(body.get("episode"), 1, 9999, "episode"))


def _targets(ident, season, episode):
    if IMDB.fullmatch(ident):
        return [(ident, season, episode)]
    guide = episode_guide.guide(ident, timeout=6)
    imdb = guide.get("imdb")
    if not isinstance(imdb, str) or not IMDB.fullmatch(imdb):
        return []
    if guide.get("movie"):
        return [(imdb, None, None)] if episode is None else []
    row = guide["episodes"].get(str(episode))
    if not row or not ((row["season"], row["episode"]) == (season, episode)
                       or (season == 1 and row.get("absolute") == episode)):
        return []
    target = (imdb, row["season"], row["episode"])
    # Some long-running shows are catalogued as a single season by the subtitle
    # index. Only use absolute numbering that the guide explicitly confirmed.
    absolute = row.get("absolute")
    if absolute and (imdb, 1, absolute) != target:
        return [target, (imdb, 1, absolute)]
    return [target]


def _webvtt(raw):
    """Rebuild plain WebVTT, with no cue styling, IDs or settings."""
    require(isinstance(raw, bytes) and 0 < len(raw) <= LIMIT)
    text = raw.decode("utf-8-sig").replace("\r\n", "\n").replace("\r", "\n").strip()
    require(text.startswith("WEBVTT\n"))
    require(not re.search(r"[\x00-\x08\x0b-\x1f\x7f]", text))
    out = ["WEBVTT\n\n"]
    last = ""
    for block in re.split(r"\n[ \t]*\n", text):
        lines = block.strip().splitlines()
        if not lines or lines[0] == "WEBVTT":
            continue
        if lines[0].isdecimal():
            lines.pop(0)
        if len(lines) < 2:
            continue
        timing = TIMING.fullmatch(lines[0].strip())
        if not timing or timing[1] >= timing[2]:
            continue
        words = []
        for line in lines[1:]:
            if len(line) > 1000:
                continue
            line = re.sub(r"<[^>]*>|\{\\[^}]*\}", "", line)
            line = html.escape(html.unescape(line.strip()), quote=False)
            if line:
                words.append(line)
        if words:
            last = max(last, timing[2])
            out.append(f"{timing[1]} --> {timing[2]}\n" + "\n".join(words) + "\n\n")
            require(len(out) <= 6001)
    # Do not advertise one-line service announcements or empty downloads.
    require(len(out) > 3)
    data = "".join(out).encode()
    require(len(data) <= LIMIT)
    h, m, s = last.split(":")
    return data, int(h) * 3600 + int(m) * 60 + float(s)


def _files(ident, season, episode):
    kind = "movie" if episode is None else "series"
    video = ident if episode is None else f"{ident}:{season}:{episode}"
    raw = stream_client.read_feed(f"{BASE}/subtitles/{kind}/{video}.json", LIMIT)
    rows = json.loads(raw)["subtitles"]
    require(isinstance(rows, list))
    seen = set()
    for row in rows[:300]:
        if not isinstance(row, dict) or row.get("lang") != "eng":
            continue
        url = row.get("url")
        if any(name.lower().replace("-", "").replace("_", "") in {
                "headers", "cookies", "proxyheaders", "requestheaders", "behaviorhints"} for name in row):
            continue
        if (not isinstance(url, str) or not FILE.fullmatch(url) or url in seen):
            continue
        seen.add(url)
        yield url
        if len(seen) >= 3:
            break


def _lookup(selection):
    tracks = {}
    try:
        for target in _targets(*selection):
            try:
                for url in _files(*target):
                    try:
                        body = _webvtt(stream_client.read_feed(url, LIMIT))
                    except (Hold, OSError, ValueError):
                        continue
                    if body not in tracks.values():
                        tracks[secrets.token_hex(16)] = body
                    if len(tracks) == 2:
                        break
            except (Hold, OSError, ValueError, KeyError, TypeError):
                continue
            if tracks:
                break
    except (Hold, OSError, ValueError, KeyError, TypeError):
        # Never expose remote text or transport errors.
        pass
    finally:
        with _lock:
            _pending.pop(selection, None)
            _cache[selection] = (time.monotonic() + (7200 if tracks else 60), tracks)
            while len(_cache) > 32:
                del _cache[next(iter(_cache))]
    return tracks


def _prune():
    now = time.monotonic()
    for selection, (expires, _) in list(_cache.items()):
        if expires <= now:
            del _cache[selection]


def discover(body):
    selection = _selection(body)
    with _lock:
        _prune()
        if selection in _cache:
            tracks = _cache[selection][1]
            future = None
        else:
            if selection not in _pending:
                if len(_pending) >= 4:
                    return []
                _pending[selection] = _pool.submit(_lookup, selection)
            future = _pending[selection]
    if future:
        try:
            tracks = future.result(timeout=14)
        except TimeoutError:
            return []
    return [dict(language="en", label="English" if i == 1 else f"English · {i}",
                 url=f"/subtitle/{token}.vtt", end=end)
            for i, (token, (_, end)) in enumerate(tracks.items(), 1)]


def track(token):
    with _lock:
        _prune()
        for _, tracks in _cache.values():
            if token in tracks:
                return tracks[token][0]
    raise Hold("This subtitle has expired. Reopen the title to refresh it.")
