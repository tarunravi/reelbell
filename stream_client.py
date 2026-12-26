"""Only a local Unix socket can supply internet streams. Missing VPN means no playback."""
import json
import os
import socket
import threading
import time
from contextlib import contextmanager

from services import Hold, require
from vpn_stream import RANGE

UNAVAILABLE = "The streaming VPN or provider is unavailable. Check Streaming and try again."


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
                meta = json.loads(source.readline(65536))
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


class Directory:
    def __init__(self, store):
        self.store = store
        self.check_lock = threading.Lock()
        self.anime_lock = threading.Lock()
        self.last_query = 0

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
        require(isinstance(query, str) and 2 <= len(query.strip()) <= 120, "Enter an anime title.")
        with self.anime_lock:
            require(time.monotonic() - self.last_query >= 2, "Wait two seconds before searching again.")
            self.last_query = time.monotonic()
        with channel("anime", query=query) as (meta, _):
            return meta["rows"]
