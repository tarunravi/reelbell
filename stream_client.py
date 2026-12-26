"""Only a local Unix socket can supply internet streams. Missing VPN means no playback."""
import json
import os
import socket
import threading
import time
from contextlib import contextmanager

from services import Hold, require
from vpn_stream import COVER_FILE, COVER_LIMIT, RANGE, SCREEN_ID

UNAVAILABLE = "The streaming VPN or provider is unavailable. Check the VPN and try again."


@contextmanager
def channel(op, **params):
    path = os.getenv("CUEHOUSE_VPN_SOCKET")
    require(path, UNAVAILABLE)
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
        sock.settimeout({"status": 6, "sites": 45}.get(op, 25))
        try:
            sock.connect(path)
            sock.sendall(json.dumps({"op": op, **params}).encode() + b"\n")
            with sock.makefile("rb") as source:
                meta = json.loads(source.readline(256 * 1024 if op == "anime" else 65536))
                require(isinstance(meta, dict) and not meta.get("error"), UNAVAILABLE)
                yield meta, source
        except (OSError, ValueError, KeyError, TypeError):
            raise Hold(UNAVAILABLE) from None


def read_feed(url, limit):
    with channel("feed", url=url) as (meta, source):
        require(0 < meta["size"] <= limit, "The video feed is too large.")
        data = source.read(meta["size"])
        require(len(data) == meta["size"], UNAVAILABLE)
        return data


def video(handler, url):
    span = handler.headers.get("Range")
    if span is not None and not RANGE.fullmatch(span):
        return handler.headers_for(416, "video/mp4", 0)
    head = handler.command == "HEAD"
    with channel("video", url=url, span=span, head=head) as (meta, source):
        headers = {"Accept-Ranges": "bytes"}
        if span:
            headers["Content-Range"] = meta["span"]
        handler.headers_for(206 if span else 200, "video/mp4", meta["size"], headers)
        if not head:
            while data := source.read1(131072):
                handler.wfile.write(data)


class Catalog:
    """Keep lookup traffic bounded and limit artwork requests to recent search results."""
    def __init__(self, op):
        self.op = op
        self.lock = threading.Lock()
        self.last_query = float("-inf")
        self.searches = {}

    def search(self, query):
        require(isinstance(query, str) and 2 <= len(query.strip()) <= 120, "Enter a title.")
        query = query.strip()
        key = query.casefold()
        with self.lock:
            now = time.monotonic()
            cached = self.searches.get(key)
            if cached and now - cached[0] < 300:
                return cached[1]
            require(now - self.last_query >= 2, "Wait two seconds before searching again.")
            self.last_query = now
        with channel(self.op, query=query) as (meta, _):
            rows = meta["rows"]
        with self.lock:
            self.searches.pop(key, None)
            self.searches[key] = (time.monotonic(), rows)
            if len(self.searches) > 32:
                del self.searches[next(iter(self.searches))]
        return rows

    def lookup(self, path):
        with self.lock:
            for _, rows in self.searches.values():
                for row in rows:
                    if row.get("poster") == path:
                        return row
        raise Hold("Unknown cover.")


def _poster(op, **params):
    with channel(op, **params) as (meta, source):
        require(0 < meta["size"] <= COVER_LIMIT and meta["mime"] in
                ("image/jpeg", "image/png", "image/webp"), UNAVAILABLE)
        data = source.read(meta["size"])
        require(len(data) == meta["size"], UNAVAILABLE)
        return data, meta["mime"]


class Directory:
    def __init__(self, store):
        self.store = store
        self.check_lock = threading.Lock()
        self.anime_catalog = Catalog("anime")
        self.screen_catalog = Catalog("screen")

    def status(self, check=False):
        try:
            with channel("status") as (meta, _):
                require(meta.get("vpn") is True)
                sites = meta.get("sites", [])
        except Hold:
            return dict(vpn=False, checked=0, sites=[])
        if meta.get("directory_error") or not sites:
            return dict(vpn=True, checked=0, sites=[], directory_error=bool(meta.get("directory_error")))
        with self.check_lock:
            cached = self.store.all("stream_directory").get("last", {})
            # Never reuse results from an older directory, even within the rate limit.
            def entries(rows):
                return [(s.get("name"), s.get("kind"), s.get("address")) for s in rows]

            if entries(cached.get("sites", [])) != entries(sites):
                cached = dict(sites=sites, checked=0)
            if check and time.time() - cached["checked"] >= 60:
                with channel("sites") as (results, _):
                    require(not results.get("directory_error"), "Check the server's site directory.")
                    cached = dict(sites=results["sites"], checked=int(time.time()))
                self.store.put("stream_directory", "last", cached)
            return dict(vpn=True, **cached)

    def anime(self, query):
        return self.anime_catalog.search(query)

    def poster(self, filename):
        require(isinstance(filename, str) and COVER_FILE.fullmatch(filename), "Unknown cover.")
        self.anime_catalog.lookup("/anime-cover/" + filename)
        return _poster("cover", filename=filename)

    def screen(self, query):
        return self.screen_catalog.search(query)

    def screen_poster(self, token):
        require(isinstance(token, str) and len(token) == 32, "Unknown cover.")
        row = self.screen_catalog.lookup("/screen-cover/" + token)
        return _poster("screen_cover", ident=row["id"])

    def seasons(self, ident):
        require(isinstance(ident, str) and SCREEN_ID.fullmatch(ident), "Invalid series.")
        with self.screen_catalog.lock:
            require(any(row.get("id") == ident and row.get("format") == "SERIES"
                        for _, rows in self.screen_catalog.searches.values() for row in rows),
                    "Search for this series again.")
        with channel("seasons", ident=ident) as (meta, _):
            return meta["rows"]
