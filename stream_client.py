"""Only a local Unix socket can supply internet streams. Missing VPN means no playback."""
import json
import os
import re
import socket
import threading
import time
from contextlib import contextmanager

from manifest import words
from services import Hold, key, require
from vpn_stream import (COVER_FILE, COVER_LIMIT, GUIDE_LIMIT, RANGE, RANKING_KINDS, RANKING_SIZE,
                        SCREEN_ID, TITLE_ART, anime_id)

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
                meta = json.loads(source.readline(256 * 1024 if op in ("anime", "trending") else 65536))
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


def read_guide(ident, limit):
    require(type(limit) is int and 0 < limit <= GUIDE_LIMIT)
    with channel("guide", ident=anime_id(ident)) as (meta, source):
        require(0 < meta["size"] <= limit, "The episode guide is too large.")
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
        self.rankings = {}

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

    def known_rows(self):
        # Caller holds the catalog lock. Searches and rankings expire independently.
        for cache in (self.searches, self.rankings):
            for _, rows in cache.values():
                yield from rows

    def lookup(self, path):
        with self.lock:
            for row in self.known_rows():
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
        self.ranking_locks = {kind: threading.Lock() for kind in RANKING_KINDS}
        self.retry_after = {}
        self.info_lock = threading.Lock()
        self.info_locks = [threading.Lock() for _ in range(4)]
        self.details = {}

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

    @staticmethod
    def chart_matches(kind, rows, releases):
        """Count distinct enabled feeds once per title, regardless of release volume."""
        if not releases:
            return rows
        names = [(words(r["title"]), r["source"]) for r in releases if r.get("source")]
        ranked = []
        for row in rows:
            title = words(row["title"])
            if kind == "movie":
                marker = re.escape(str(row.get("year") or "unknown"))
            else:
                marker = r"(?:s\d{1,3}e\d{1,4}|\d{1,3}x\d{1,4})"
            pattern = re.compile(r"^" + re.escape(title) + " " + marker + r"\b")
            count = len({source for name, source in names if title and pattern.match(name)})
            ranked.append(dict(row, feedCount=count) if count else row)
        return ranked

    def top_ten(self, kind, days, releases=()):
        """Rank daily catalog snapshots by points, giving each UTC day equal weight."""
        require(type(days) is int and days in (7, 30), "Choose a week or month.")
        current = self.trending(kind)
        day = int(time.time() // 86400)
        catalog = self.anime_catalog if kind == "anime" else self.screen_catalog
        with self.ranking_locks[kind]:
            current = self.chart_matches(kind, current, releases)
            history = self.store.all("chart_days").get(kind, {})
            history = {d: rows for d, rows in history.items() if day - 30 < int(d) <= day}
            if history.get(str(day)) != current:
                history[str(day)] = current
                self.store.put("chart_days", kind, history)
            points, latest = {}, {}
            for d in sorted(history, key=int):
                if int(d) <= day - days:
                    continue
                for rank, row in enumerate(history[d][:RANKING_SIZE]):
                    ident = row["id"]
                    points[ident] = points.get(ident, 0) + RANKING_SIZE - rank + min(row.get("feedCount", 0), 3)
                    latest[ident] = row
            top = [latest[i] for i in sorted(points, key=points.get, reverse=True)[:10]]
            with catalog.lock:
                catalog.rankings[(kind, days)] = (time.monotonic(), top)
            return top

    def trending(self, kind):
        require(kind in RANKING_KINDS, "Unknown ranking.")
        catalog = self.anime_catalog if kind == "anime" else self.screen_catalog
        # Serialize refreshes for the same list without blocking search or the other lists.
        with self.ranking_locks[kind]:
            now = time.monotonic()
            with catalog.lock:
                updated, rows = catalog.rankings.get(kind, (0, []))
            if rows and now - updated < 900:
                return rows
            if now >= self.retry_after.get(kind, 0):
                try:
                    with channel("trending", kind=kind) as (meta, _):
                        latest = meta["rows"]
                        require(isinstance(latest, list) and 0 < len(latest) <= RANKING_SIZE)
                except Hold:
                    self.retry_after[kind] = time.monotonic() + 60
                else:
                    with catalog.lock:
                        catalog.rankings[kind] = (time.monotonic(), latest)
                    return latest
            require(rows and now - updated < 86400, "Rankings are unavailable. Try again in a minute.")
            return rows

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
                        for row in self.screen_catalog.known_rows()),
                    "Search for this series again.")
        with channel("seasons", ident=ident) as (meta, _):
            return meta["rows"]

    def title_info(self, body):
        ident = body.get("id")
        if isinstance(ident, str) and SCREEN_ID.fullmatch(ident):
            catalog = self.screen_catalog
        else:
            ident = anime_id(ident)
            catalog = self.anime_catalog
        with catalog.lock:
            row = next((r for r in catalog.known_rows() if r.get("id") == ident), None)
            require(row, "Search for this title again.")
            if catalog is self.anime_catalog:
                kind = "anime"
            else:
                kind = row["format"].lower()
        # Coalesce duplicate requests for the same title. Never hold the catalog
        # lock or block unrelated artwork while a provider request is in flight.
        token = key(ident)
        with self.info_locks[int(token[0], 16) % len(self.info_locks)]:
            with self.info_lock:
                cached = self.details.get(ident)
            if cached and time.monotonic() - cached[0] < 3600:
                return cached[1]
            pictures = {}

            def local(address):
                if isinstance(address, str) and TITLE_ART.fullmatch(address):
                    token = key(address)
                    pictures[token] = address
                    return "/title-art/" + token
                return ""

            with channel("title_info", ident=ident, kind=kind) as (meta, _):
                info = meta["info"]
                info["backdrop"] = local(info["backdrop"])
                for person in info["cast"]:
                    person["photo"] = local(person["photo"])
            with self.info_lock:
                self.details.pop(ident, None)
                self.details[ident] = (time.monotonic(), info, pictures)
                if len(self.details) > 48:
                    del self.details[next(iter(self.details))]
            return info

    def title_art(self, token):
        require(isinstance(token, str) and len(token) == 32, "Unknown title artwork.")
        with self.info_lock:
            address = next((art[token] for _, _, art in self.details.values() if token in art), None)
        require(address, "Unknown title artwork.")
        return _poster("title_art", address=address)


@contextmanager
def encoder_input(url):
    """Expose a single resolved VPN stream to FFmpeg for this playback only."""
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    import secrets

    path = "/" + secrets.token_hex(24)

    class Reader(BaseHTTPRequestHandler):
        timeout = 10

        def log_message(self, *args):
            pass

        def headers_for(self, status, mime, size, headers=None):
            self.send_response(status)
            self.send_header("Content-Type", mime)
            self.send_header("Content-Length", str(size))
            for name, value in (headers or {}).items():
                self.send_header(name, value)
            self.end_headers()

        def do_GET(self):
            if self.path != path:
                return self.send_error(404)
            try:
                video(self, url)
            except (Hold, OSError):
                self.close_connection = True

    with ThreadingHTTPServer(("127.0.0.1", 0), Reader) as server:
        thread = threading.Thread(target=server.serve_forever, args=(0.1,), daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}{path}"
        finally:
            server.shutdown()
            thread.join()
