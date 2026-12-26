"""An episode guide for an exact AniList ID. Only the home VPN reader can fetch metadata."""
from concurrent.futures import ThreadPoolExecutor, TimeoutError
from copy import deepcopy
import html
import json
import re
import threading
import time
import unicodedata

from services import Hold, require
import stream_client

LIMIT = 1024 * 1024
UNAVAILABLE = "Episode names are unavailable. Try again shortly."
_cache = {}
_pending = {}
_lock = threading.Lock()
_pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="episode-guide")


def _number(value, high=9999999999):
    if isinstance(value, str) and re.fullmatch(r"[1-9][0-9]{0,9}", value):
        value = int(value)
    if type(value) is int and 0 < value <= high:
        return value


def _title(value):
    if not isinstance(value, str) or len(value) > 512:
        return ""
    text = html.unescape(value).replace(chr(96), "’")
    if any(unicodedata.category(char).startswith("C") for char in text):
        return ""
    text = " ".join(text.split())
    if len(text) > 200 or re.search(
            r"(?i)[<>\\]|://|//|www\.|\b(?:javascript|data|magnet):|\b[a-z0-9_]{32,}|"
            r"\b[a-z0-9-]+\.[a-z]{2,}(?:[/:?]|\b)|[?&]\w+=", text):
        return ""
    if re.fullmatch(r"(?i)(?:episode|ep\.?)\s*#?\s*\d+|tba|tbd|unknown|n/a|\d+", text):
        return ""
    return text


def _parse(raw, ident):
    require(isinstance(raw, bytes) and 0 < len(raw) <= LIMIT)
    data = json.loads(raw.decode("utf-8-sig"))
    mappings = data["mappings"]
    require(_number(mappings.get("anilist_id")) == ident)
    imdb = mappings.get("imdb_id")
    if not isinstance(imdb, str) or not re.fullmatch(r"tt[0-9]{7,10}", imdb):
        imdb = None
    episodes = {}
    for key, row in data["episodes"].items():
        number = _number(key, 9999)
        if not number or not isinstance(row, dict):
            continue
        season = _number(row.get("seasonNumber"), 999)
        episode = _number(row.get("episodeNumber"), 9999)
        names = row.get("title")
        if not season or episode != number or not isinstance(names, dict):
            continue
        title = _title(names.get("en")) or _title(names.get("x-jat")) or _title(names.get("ja"))
        if title:
            episodes[key] = dict(title=title, season=season, episode=episode)
    return dict(episodes=episodes, imdb=imdb, kitsu=_number(mappings.get("kitsu_id")))


def _fetch(ident):
    try:
        data = _parse(stream_client.read_feed(f"https://api.ani.zip/mappings?anilist_id={ident}", LIMIT), ident)
    except Exception:
        data = None
    with _lock:
        _pending.pop(ident, None)
        _cache.pop(ident, None)
        _cache[ident] = (time.monotonic() + (900 if data else 30), data)
        if len(_cache) > 32:
            del _cache[next(iter(_cache))]
    return data


def guide(ident):
    ident = _number(ident)
    require(ident, "Choose a valid AniList series.")
    with _lock:
        expires, cached = _cache.get(ident, (0, None))
        if expires > time.monotonic():
            require(cached, UNAVAILABLE)
            return deepcopy(cached)
        if ident not in _pending:
            require(len(_pending) < 4, UNAVAILABLE)
            _pending[ident] = _pool.submit(_fetch, ident)
        future = _pending[ident]
    try:
        result = future.result(timeout=3)
    except TimeoutError:
        raise Hold(UNAVAILABLE) from None
    require(result, UNAVAILABLE)
    return deepcopy(result)
