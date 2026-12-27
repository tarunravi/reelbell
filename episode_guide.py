"""Episode guides and film mappings for exact AniList IDs. Only the home VPN reader can fetch metadata."""
from concurrent.futures import ThreadPoolExecutor, TimeoutError
from copy import deepcopy
import html
import json
import re
import threading
import time
import unicodedata
from urllib.parse import quote, urlencode

from services import Hold, require
import stream_client
from streams import FEED_LIMIT

LIMIT = stream_client.GUIDE_LIMIT
UNAVAILABLE = "Episode names are unavailable. Try again shortly."
_cache = {}
_pending = {}
_partial = {}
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


def _cinemeta(path):
    raw = stream_client.read_feed("https://v3-cinemeta.strem.io/" + path, FEED_LIMIT)
    require(isinstance(raw, bytes) and 0 < len(raw) <= FEED_LIMIT)
    return json.loads(raw.decode("utf-8-sig"))


def _catalog_item(row, kind):
    if not isinstance(row, dict) or row.get("type") != kind:
        return False
    genres = row.get("genres", [])
    return isinstance(genres, list)


def _series(row, title):
    return _catalog_item(row, "series") and _title(row.get("name")).casefold() == title.casefold()


def _film_imdb(tmdb, deadline):
    # Localized film titles are unreliable search keys. Only the verified
    # numeric TMDB ID is sent, and Cinemeta must confirm the reverse mapping.
    if time.monotonic() >= deadline:
        return
    query = f'SELECT DISTINCT ?imdb WHERE {{ ?film wdt:P4947 "{tmdb}"; wdt:P345 ?imdb. }} LIMIT 2'
    endpoint = "https://query.wikidata.org/sparql?" + urlencode({"format": "json", "query": query})
    raw = stream_client.read_feed(endpoint, 16384)
    require(isinstance(raw, bytes) and 0 < len(raw) <= 16384)
    rows = json.loads(raw.decode("utf-8-sig"))["results"]["bindings"]
    require(isinstance(rows, list) and len(rows) == 1)
    field = rows[0]["imdb"]
    ident = field["value"]
    require(field["type"] == "literal" and isinstance(ident, str) and re.fullmatch(r"tt[0-9]{7,10}", ident))
    if time.monotonic() >= deadline:
        return
    meta = _cinemeta("meta/movie/" + ident + ".json")["meta"]
    require(_catalog_item(meta, "movie") and meta.get("id") == ident and _number(meta.get("moviedb_id")) == tmdb)
    return ident


def _verified_imdb(title, ids, deadline):
    if time.monotonic() >= deadline:
        return
    matches = _cinemeta("catalog/series/top/search=" + quote(title, safe="") + ".json")["metas"]
    require(isinstance(matches, list))
    candidates = [row for row in matches if _series(row, title)]
    require(len(candidates) == 1)
    ident = candidates[0].get("id")
    require(isinstance(ident, str) and re.fullmatch(r"tt[0-9]{7,10}", ident))
    if time.monotonic() >= deadline:
        return
    meta = _cinemeta("meta/series/" + ident + ".json")["meta"]
    require(_series(meta, title) and meta.get("id") == ident)
    # The name is only a lookup key. Every supplied provider ID must independently agree.
    require(ids and all(_number(meta.get(key)) == value for key, value in ids.items()))
    return ident


def _parse(raw, ident, *, deadline=None):
    require(isinstance(raw, bytes) and 0 < len(raw) <= LIMIT)
    data = json.loads(raw.decode("utf-8-sig"))
    mappings = data["mappings"]
    require(_number(mappings.get("anilist_id")) == ident)
    imdb = mappings.get("imdb_id")
    if not isinstance(imdb, str) or not re.fullmatch(r"tt[0-9]{7,10}", imdb):
        imdb = None
    if mappings.get("type") == "MOVIE":
        # A film may carry a synthetic episode 1 in the provider response.
        # It must never be treated as a season of a series.
        tmdb = _number(mappings.get("themoviedb_id"))
        result = dict(movie=True, episodes={}, imdb=imdb, kitsu=_number(mappings.get("kitsu_id")), tmdb=tmdb)
        if deadline is not None and mappings.get("imdb_id") is None and tmdb:
            with _lock:
                _partial[ident] = result
            try:
                result = dict(result, imdb=_film_imdb(tmdb, deadline))
            except Exception:
                pass  # Direct Kitsu and TMDB film IDs still work independently.
        return result
    episodes = {}
    for key, row in data["episodes"].items():
        number = _number(key, 9999)
        if not number or not isinstance(row, dict):
            continue
        season = _number(row.get("seasonNumber"), 999)
        episode = _number(row.get("episodeNumber"), 9999)
        absolute = _number(row.get("absoluteEpisodeNumber"), 9999)
        # Ani.zip keys may be season-local (8 → 178) or absolute (63 → S05E03).
        if not season or not episode or number not in (episode, absolute):
            continue
        names = row.get("title")
        names = names if isinstance(names, dict) else {}
        title = _title(names.get("en")) or _title(names.get("x-jat")) or _title(names.get("ja"))
        if title or absolute:
            episodes[key] = dict(title=title, season=season, episode=episode)
            _details(episodes[key], row.get("image"), row.get("overview") or row.get("summary"), row.get("airDate"))
            if absolute:
                episodes[key]["absolute"] = absolute
    result = dict(episodes=episodes, imdb=imdb, kitsu=_number(mappings.get("kitsu_id")))
    if deadline is not None and mappings.get("imdb_id") is None and mappings.get("type") == "TV":
        titles = data.get("titles")
        title = _title(titles.get("en")) if isinstance(titles, dict) else ""
        ids = {field: _number(mappings[key]) for key, field in
               (("themoviedb_id", "moviedb_id"), ("thetvdb_id", "tvdb_id")) if mappings.get(key) is not None}
        if title and ids and all(ids.values()):
            # A slow optional lookup must never hide a valid Kitsu route from a waiting caller.
            with _lock:
                _partial[ident] = result
            try:
                result = dict(result, imdb=_verified_imdb(title, ids, deadline))
            except Exception:
                pass
    return result


def _fetch(ident):
    try:
        deadline = time.monotonic() + 6
        data = _parse(stream_client.read_guide(ident, LIMIT), ident, deadline=deadline)
    except Exception:
        data = None
    with _lock:
        _pending.pop(ident, None)
        _partial.pop(ident, None)
        _cache.pop(ident, None)
        _cache[ident] = (time.monotonic() + (900 if data else 30), data)
        if len(_cache) > 32:
            del _cache[next(iter(_cache))]
    return data


def guide(ident, *, timeout=9):
    ident = _number(ident, 999999999)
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
    # Reserve part of the caller's budget for Kitsu when only the optional
    # Cinemeta lookup is still running. A slow guide still gets its full budget.
    deadline = time.monotonic() + timeout
    try:
        result = future.result(timeout=min(6, timeout * .75))
    except TimeoutError:
        with _lock:
            result = _partial.get(ident)
        if result is None:
            try:
                result = future.result(timeout=max(0, deadline - time.monotonic()))
            except TimeoutError:
                with _lock:
                    result = _partial.get(ident)
    require(result, UNAVAILABLE)
    return deepcopy(result)


# Episode stills use the same VPN-only reader as the guides. The client sees
# opaque IDs, never an upstream address or an arbitrary image proxy.
_stills = {}
_STILL = re.compile(r"https://(?:artworks\.thetvdb\.com/banners/[A-Za-z0-9_/-]+|static\.tvmaze\.com/uploads/images/medium_landscape/\d+/\d+|episodes\.metahub\.space/tt\d+/\d+/\d+/w780)\.(?:jpg|png|webp)")


def _details(row, image, overview, date):
    from services import key
    if isinstance(image, str) and _STILL.fullmatch(image):
        token = key(image)
        with _lock:
            _stills[token] = image
            if len(_stills) > 5000:
                _stills.pop(next(iter(_stills)))
        row["still"] = "/episode-art/" + token
    if isinstance(overview, str):
        row["overview"] = html.unescape(re.sub(r"<[^>]+>", "", overview[:1200])).strip()[:500]
    if isinstance(date, str) and re.match(r"^\d{4}-\d\d-\d\d", date):
        row["date"] = date[:10]
    return row


def still(token):
    with _lock:
        address = _stills.get(token)
    require(address, UNAVAILABLE)
    data = stream_client.read_feed(address, FEED_LIMIT)
    if data.startswith(b"\xff\xd8\xff"):
        return data, "image/jpeg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return data, "image/png"
    require(data[:4] == b"RIFF" and data[8:12] == b"WEBP", UNAVAILABLE)
    return data, "image/webp"


def television(ident, season):
    require(isinstance(ident, str) and re.fullmatch(r"tt\d{7,10}", ident) and
            type(season) is int and 0 <= season <= 999, UNAVAILABLE)
    meta = _cinemeta("meta/series/" + ident + ".json")["meta"]
    require(meta.get("id") == ident and meta.get("type") == "series", UNAVAILABLE)
    result = {}
    for v in meta.get("videos", []):
        n = _number(v.get("number"), 9999)
        if n and v.get("season") == season:
            show, ep = _number(meta.get("tvdb_id")), _number(v.get("tvdb_id"))
            image = f"https://artworks.thetvdb.com/banners/episodes/{show}/{ep}.jpg" if show and ep else v.get("thumbnail")
            result[str(n)] = _details(dict(title=_title(v.get("name")), season=season, episode=n),
                                      image, v.get("overview"), v.get("firstAired"))
    return result
