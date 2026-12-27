"""Find configured stream IDs and verify MP4 headers or HLS playlists through the private VPN reader."""
from concurrent.futures import ThreadPoolExecutor, wait
import re
import threading
import time
from urllib.parse import urlsplit

import core
from hls_relay import check_playlist
from manifest import words
from picks import rank_releases, SEASON
from requests_db import integer
from services import Hold, require
import stream_client
import stream_languages

SAMPLE = 4096
LIMIT = 12
TIMEOUT = 16
SUB = re.compile(r"\b(?:multi ?sub|sub(?:title)?s?|subbed|subtitled)\b")
DUB = re.compile(r"\b(?:dub(?:bed)?|dubs)\b")
VOICE = r"(?:(?:en|english|eng|japanese|jpn)[ ._-]+)?(?:multi[ ._-]?sub|sub(?:title)?s?|subbed|subtitled|dub(?:bed)?|dubs)"
TAG = re.compile(
    rf"(?i)(?:\s*[\[(]\s*|\s+)({VOICE})(?:\s*\+\s*{VOICE})?"
    r"(?:\s*[\])]|(?=\s+\d{3,4}p\b|\s*$))"
)


def _language(title, source):
    for text in (words(title), words(source)):
        found = [name for name, pattern in (("Sub", SUB), ("Dub", DUB)) if pattern.search(text)]
        if found:
            return " + ".join(found)
    return ""


def _matches(items, body):
    """Apply the same exact title, season and pack exclusions used for downloads."""
    require(isinstance(body, dict) and not body.keys() - {
        "title", "aliases", "year", "season", "episode", "refresh", "id", "index"
    } and type(body.get("refresh", False)) is bool, "Check the stream selection.")
    if "index" in body:
        require(isinstance(body["index"], str) and re.fullmatch(r"archive|feeds|[a-f0-9]{32}", body["index"]),
                "Invalid stream index.")
    if "id" in body:
        ident = body["id"]
        require(type(ident) in (int, str) and re.fullmatch(r"(?:tt[0-9]{7,10}|[1-9][0-9]{0,9})", str(ident)),
                "Check the catalog ID.")
    season = episode = None
    if "season" in body or "episode" in body:
        season = integer(body.get("season"), 0, 999, "season")
        episode = integer(body.get("episode"), 1, 9999, "episode")
    entries = {}
    candidates = []
    for item in items:
        title = TAG.sub(" ", item["title"]).strip()
        if SEASON.match(words(title)):
            # Some feeds put the series name on the feed and just SxxExx on each item.
            title = TAG.sub(" ", item["source"]) + " " + title
        entries[item["id"]] = item
        candidates.append(dict(id=item["id"], title=title, checkable=True))
    ranked = rank_releases(candidates, body.get("title"), aliases=body.get("aliases", ()),
                           season=season, episode=episode, year=body.get("year"))
    rows = []
    for candidate in ranked:
        item = entries[candidate["id"]]
        rows.append(dict(id=item["id"], title=item["title"], source=item["source"], kind="Stream",
                         episode=f"S{season:02d}E{episode:02d}" if episode else "", year=body.get("year") or "",
                         quality=candidate["quality"], language=_language(item["title"], item["source"])))
    # A large feed should not crowd a separate saved link out of the probe window.
    preferred, other = {}, []
    for row in rows:
        key = row["source"]
        if key in preferred:
            other.append(row)
        else:
            preferred[key] = row
    return [*preferred.values(), *other]


def _status(error="", ms=None):
    return dict(ok=not error, error=error, ms=ms, checked=int(time.time()))


def _missing_movie_box(sample, total):
    """Reject a media-data box that leaves no room for the required movie metadata.

    Only inspect complete top-level headers in the opening range. An mdat size
    of zero extends to EOF. That is valid only if moov came first.
    """
    pos = int.from_bytes(sample[:4], "big")
    while pos + 8 <= len(sample):
        kind = sample[pos + 4:pos + 8]
        if kind == b"moov":
            return False
        size = int.from_bytes(sample[pos:pos + 4], "big")
        if size == 1:
            if pos + 16 > len(sample):
                break
            size = int.from_bytes(sample[pos + 8:pos + 16], "big")
            if size < 16:
                return True
        if kind == b"mdat" and (size == 0 or pos + size + 8 > total):
            return True
        if size == 0:
            break
        if size < 8 or pos + size > total:
            return True
        pos += size
    return False


def _probe(streams, ident):
    try:
        address = streams.resolve(ident)
    except Hold:
        return _status("This stream changed. Refresh the feed and try again.")
    started = time.monotonic()
    if urlsplit(address).path.lower().endswith(".m3u8"):
        try:
            check_playlist(ident, address)
        except (OSError, ValueError, TypeError, Hold):
            return dict(_status("HLS playlist or first video segment unavailable. Try another source."), hls=True)
        return dict(_status(ms=max(1, round((time.monotonic() - started) * 1000))), hls=True)
    try:
        # The reader requires HTTP 206, video/mp4 and an exact Content-Range before sending data.
        with stream_client.channel("video", url=address, span=f"bytes=0-{SAMPLE - 1}", head=False) as (meta, data):
            size = meta.get("size")
            span = re.fullmatch(r"bytes 0-(\d{1,4})/([1-9]\d{0,15})", meta.get("span") or "")
            if (type(size) is not int or not span or int(span[1]) + 1 != size
                    or size != min(SAMPLE, int(span[2]))):
                return _status("The source returned an invalid byte range.")
            sample = data.read(size)
        if len(sample) != size:
            return _status("The source stopped before the MP4 header arrived.")
        if sample[4:8] != b"ftyp" or not 16 <= int.from_bytes(sample[:4], "big") <= size:
            return _status("The response has no recognizable MP4 header.")
        if _missing_movie_box(sample, int(span[2])):
            return _status("The MP4 has no room for playback metadata. Choose a different source.")
        return _status(ms=max(1, round((time.monotonic() - started) * 1000)))
    except (OSError, ValueError, TypeError, Hold):
        return _status("This source didn’t return a seekable MP4.")


class StreamChoices:
    """One shared pool per app. Only IDs from the current stream snapshot enter the pool."""
    def __init__(self, streams):
        self.streams = streams
        self.pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix="stream-check")
        self.lock = threading.Lock()
        self.pending = {}
        self.cache = {}

    def _measure(self, ident):
        try:
            result = _probe(self.streams, ident)
        except Exception:
            # Never put upstream exceptions, URLs or signed parameters in API responses.
            result = _status("This stream could not be checked. Refresh the feed and try again.")
        with self.lock:
            self.pending.pop(ident, None)
            self.cache[ident] = (time.monotonic() + (45 if result["ok"] else 10), result)
            if len(self.cache) > 256:
                del self.cache[next(iter(self.cache))]
        return result

    def _candidates(self, body, prefs):
        matches = _matches(self.streams.items() if body.get("index", "feeds") == "feeds" else [], body)
        if body.get("index") == "archive":
            require("id" in body and prefs, "Select a catalog title.")
            saved = {item["url"] for row in self.streams.store.all("streams").values()
                     for item in row["items"].values()}
            rows, message = self.streams.archive.find(body, prefs, saved)
            return rows, rows, message
        if prefs:
            filtered = []
            for row in matches:
                result = stream_languages.select(row["title"] + " / " + row["source"], (), prefs)
                if result:
                    filtered.append(dict(row, language=result[0]))
            matches = filtered
        # Index lookups take only validated catalog selectors. Their URLs never enter the response.
        warning = ""
        indexed = []
        lookup = getattr(self.streams, "index_items", None)
        if "id" in body and lookup and body.get("index") != "feeds":
            try:
                notes = []
                indexed = lookup(body, prefs, notes) if prefs else lookup(body)
                if not indexed:
                    warning = " • ".join(notes)
            except (Hold, OSError):
                warning = "Stream indexes didn’t respond. Try again shortly."
            seen = {item["id"] for item in matches}
            for item in indexed:
                if item["id"] in seen:
                    continue
                seen.add(item["id"])
                matches.append(dict(id=item["id"], title=item["title"], source=item["source"], kind="Stream",
                                    language=item.get("language") or "", quality=item.get("quality") or "Unknown",
                                    episode=item.get("episode") or "", year=item.get("year") or ""))
                if item.get("captions"):
                    matches[-1]["captions"] = item["captions"]
        return matches, indexed, warning

    def _check(self, selected, refresh):
        results, checks = {}, {}
        with self.lock:
            for row in selected:
                ident = row["id"]
                expires, cached = self.cache.get(ident, (0, None))
                if ident in self.pending:
                    checks[ident] = self.pending[ident]
                elif not refresh and expires > time.monotonic():
                    results[ident] = cached
                elif len(self.pending) < LIMIT:
                    checks[ident] = self.pending[ident] = self.pool.submit(self._measure, ident)
                else:
                    results[ident] = _status("Other streams are being checked. Retry shortly.")
        if checks:
            wait(checks.values(), timeout=TIMEOUT)
            for ident, future in checks.items():
                results[ident] = (future.result() if future.done()
                                  else _status("Still waiting for this source. Retry shortly."))
        return results

    def find(self, body, prefs=None):
        matches, indexed, warning = self._candidates(body, prefs)
        if not matches:
            return dict(rows=[], message=warning or ("No verified match for your stream languages. Check Settings → Online video." if prefs else "No matching video in your configured sources."))
        selected = matches[:LIMIT]
        results = self._check(selected, body.get("refresh", False))
        # Signed URL rotation invalidates the old ID. A refresh can also retitle a retained ID.
        current = {item["id"]: item["title"] for item in self.streams.items()}
        if body.get("index") == "archive":
            current.update((r["id"], r["title"]) for r in indexed if self.streams.archive.resolve(r["id"]))
        elif indexed:
            snapshot = getattr(self.streams, "current_index_items", None)
            current.update((item["id"], item["title"]) for item in (snapshot() if snapshot else indexed))
        rows = [dict(row, **results[row["id"]]) for row in selected
                if current.get(row["id"]) == row["title"]]
        rows = core.order_sources(rows)
        if body.get("index") == "archive":
            rows.sort(key=lambda row: (row["ok"], int(row["quality"][:-1])), reverse=True)
        message = ""
        if not rows:
            message = "The stream list changed. Check again."
        elif not rows[0]["ok"]:
            message = "No source passed the playback check."
        elif len(matches) > LIMIT:
            message = f"Checked the first {LIMIT} of {len(matches)} matches."
        return dict(rows=rows, message=" ".join(filter(None, [message, warning])))
