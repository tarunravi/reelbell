"""Private MP4 links and feed snapshots. Only a playback handler may resolve an item URL."""
from itertools import islice
import re
import secrets
import threading
import urllib.parse as url
import xml.etree.ElementTree as xml

from services import Hold, key, label, require
from sources import _address

MAX_SOURCES = 32
MAX_ITEMS = 128
FEED_LIMIT = 1024 * 1024
MISSING = "Stream source unavailable. Refresh your list."


def _title(value):
    if not isinstance(value, str):
        return ""
    text = value.strip()
    if (text != label(text) or text == "Private entry"
            or re.search(r"[<>\x7f-\x9f\ud800-\udfff\u202a-\u202e\u2066-\u2069]", text)):
        return ""
    return text


def _mp4(address, mime=""):
    path = url.unquote(_address(address).path).lower()
    if mime:
        return mime == "video/mp4" and not path.endswith(
            (".m3u", ".m3u8", ".mpd", ".pls", ".torrent", ".xspf", ".ism", ".ismc"))
    return path.endswith(".mp4")


def _enclosures(body, endpoint):
    require(isinstance(body, bytes) and len(body) <= FEED_LIMIT, "The video feed is too large.")
    try:
        text = body.decode("utf-8-sig")
        require("\0" not in text and not re.search(r"<!DOCTYPE|<!ENTITY", text, re.I),
                "Use a video feed without document declarations.")
        root = xml.fromstring(text)
    except (UnicodeError, xml.ParseError, ValueError):
        raise Hold("Expected a UTF-8 RSS or Atom video feed.") from None
    tag = root.tag.split("}")[-1]
    if tag == "rss":
        entries = root.iterfind("{*}channel/{*}item")
        links = "{*}enclosure"
    else:
        require(tag == "feed", "Expected an RSS or Atom video feed.")
        entries = root.iterfind("{*}entry")
        links = "{*}link[@rel='enclosure']"

    host = _address(endpoint).hostname
    results = {}
    for entry in islice(entries, 500):
        title = _title(entry.findtext("{*}title"))
        if not title:
            continue
        for node in islice(entry.iterfind(links), 8):
            href = node.get("href") or node.get("url")
            if not href or len(href) > 4096 or re.search(r"[\x00-\x20\x7f\\#]", href):
                continue
            mime = node.get("type", "").partition(";")[0].strip().lower()
            try:
                link = url.urljoin(endpoint, href)
                if _address(link).hostname != host or not _mp4(link, mime):
                    continue
            except (Hold, ValueError):
                continue
            results.setdefault(link, title)
            break
        if len(results) >= MAX_ITEMS:
            break
    require(results, "No supported videos. Use titled MP4 enclosures on the feed’s HTTPS host.")
    return results


def _summary(row):
    return dict(id=row["id"], name=row["name"], kind=row["kind"],
                count=len(row["items"]), error=row["error"])


class Streams:
    def __init__(self, store, read):
        self.store = store
        self.read = read  # The caller supplies a VPN-only reader with public DNS checks and no redirects.
        self.lock = threading.Lock()
        self.refreshing = set()
        from stream_indexes import Indexes
        self.indexes = Indexes(self, FEED_LIMIT)

    def list(self):
        return [_summary(row) for row in self.store.all("streams").values()]

    def items(self):
        return [dict(id=ident, title=item["title"], source=row["name"], kind="Stream", episode="", year="")
                for row in self.store.all("streams").values() for ident, item in row["items"].items()]

    def index_items(self, body):
        return self.indexes.lookup(body)

    def current_index_items(self):
        return self.indexes.current()

    def resolve(self, ident):
        require(isinstance(ident, str), MISSING)
        for row in self.store.all("streams").values():
            if ident in row["items"]:
                return row["items"][ident]["url"]
        link = self.indexes.resolve(ident)
        if link:
            return link
        raise Hold("This video is no longer listed. Refresh your streams.")

    def _load(self, row):
        if row["kind"] == "index":
            return self.indexes.configure(row)
        if row["kind"] == "video":
            entries = {row["url"]: row["name"]}
        else:
            try:
                body = self.read(row["url"], FEED_LIMIT)
            except Exception:
                raise Hold("Couldn’t load the video feed. Check the VPN and feed URL.") from None
            entries = _enclosures(body, row["url"])
        # Changing a signed URL invalidates the old player ID, including outstanding range requests.
        row["items"] = {key((row["id"], link)): dict(title=title, url=link)
                        for link, title in entries.items()}
        row["error"] = ""

    def _available(self, row):
        rows = self.store.all("streams")
        require(len(rows) < MAX_SOURCES, "Remove an unused stream source first.")
        if row["kind"] == "index":
            from stream_indexes import MAX_INDEXES
            require(sum(r["kind"] == "index" for r in rows.values()) < MAX_INDEXES,
                    "Remove an unused stream index first.")
        for source in rows.values():
            require(source["name"].casefold() != row["name"].casefold(), "Stream name already in use.")
            require(source["url"] != row["url"], "This stream has already been added.")

    def add(self, body):
        name = _title(body.get("name"))
        kind, address = body.get("kind"), body.get("url")
        require(name and len(name) <= 64, "Choose a short name without credentials or URLs.")
        require(kind in ("feed", "video", "index"), "Choose a video feed, stream index or MP4 link.")
        _address(address)
        if kind == "video":
            require(_mp4(address), "Use a direct HTTPS link ending in .mp4.")
        row = dict(id=secrets.token_hex(16), name=name, kind=kind, url=address)
        self._available(row)
        self._load(row)
        with self.lock:
            self._available(row)
            self.store.put("streams", row["id"], row)
        return _summary(row)

    def refresh(self, ident):
        with self.lock:
            require(isinstance(ident, str), MISSING)
            row = self.store.all("streams").get(ident)
            require(row, MISSING)
            require(ident not in self.refreshing, "This video feed is already refreshing.")
            self.refreshing.add(ident)
        try:
            try:
                self._load(row)
            except Hold as exc:
                row["error"] = str(exc)  # Keep the previous snapshot on a failed refresh.
            with self.lock:
                require(ident in self.store.all("streams"), MISSING)
                self.store.put("streams", ident, row)
                if row["kind"] == "index" and not row["error"]:
                    self.indexes.discard(ident)
            require(not row["error"], row["error"])
            return _summary(row)
        finally:
            with self.lock:
                self.refreshing.discard(ident)

    def remove(self, ident):
        with self.lock:
            require(isinstance(ident, str) and ident in self.store.all("streams"), MISSING)
            self.store.put("streams", ident, None)
            self.indexes.discard(ident)
        return {"ok": True}
