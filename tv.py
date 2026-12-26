"""Private Roku listener. Never mount the desktop request handler here."""
from collections import deque
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import ipaddress
import json
import os
import re
import secrets
import threading
import time

import media
from services import Hold, require
from tv_hls import Playback

NETWORKS = tuple(map(ipaddress.IPv4Network, ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")))


def private(host):
    address = ipaddress.IPv4Address(host)
    return any(address in net for net in NETWORKS)


def digest(token):
    return hashlib.sha256(token.encode()).hexdigest()


class Gateway:
    def __init__(self, app):
        self.app = app
        self.url = ""
        self.lock = threading.RLock()
        self.encoder = threading.BoundedSemaphore(1)
        self.probes = threading.BoundedSemaphore(2)
        self.device = app.store.all("tv").get("device", {})
        self.code = None
        self.playback = None
        self.pair_requests = deque()
        self.requests = deque()

    def action(self, route, body):
        with self.lock:
            if route == "tv_status":
                return dict(enabled=bool(self.url), url=self.url, paired=bool(self.device),
                            name=self.device.get("name", ""))
            if route == "tv_code":
                require(self.url, "TV listener disabled")
                self.code = f"{secrets.randbelow(100000000):08d}"
                self.deadline = time.monotonic() + 300
                self.attempts = 5
                return dict(code=self.code, expires=int(time.time()) + 300, url=self.url)
            if route == "tv_revoke":
                self.replace(None)
                return dict(ok=True)
            raise Hold("Unknown action")

    def replace(self, device):
        self.app.store.put("tv", "device", device)
        self.device = device or {}
        self.code = self.playback = None

    def pair(self, body):
        with self.lock:
            if not self.code or time.monotonic() >= self.deadline:
                self.code = None
                return None
            self.attempts -= 1
            code = body.get("code")
            if (not isinstance(code, str) or not re.fullmatch("[0-9]{8}", code)
                    or not secrets.compare_digest(self.code, code)):
                if not self.attempts:
                    self.code = None
                return None
            token = secrets.token_urlsafe(32)
            self.replace(dict(digest=digest(token), name="Roku"))
            return dict(token=token)

    def authorized(self, headers):
        values = headers.get_all("Authorization", [])
        if len(values) != 1 or not re.fullmatch("Bearer [A-Za-z0-9_-]{43}", values[0]):
            return False
        return secrets.compare_digest(self.device.get("digest", ""), digest(values[0][7:]))

    def allow(self, bucket, limit):
        now = time.monotonic()
        with self.lock:
            while bucket and bucket[0] <= now - 60:
                bucket.popleft()
            if len(bucket) >= limit:
                return False
            bucket.append(now)
            return True

    def home(self):
        library = self.app.library
        entries = [{k: e.get(k, [] if k == "genres" else "") for k in
                    ("id", "title", "year", "episode", "kind", "overview", "genres")}
                   for e in library.values()]
        history = {i: {k: row[k] for k in ("position", "duration", "done")}
                   for i, row in self.app.store.all("history").items() if i in library}
        saved = {i: True for i in self.app.store.all("saved") if i in library}
        return dict(library=entries, history=history, saved=saved)


class Listener(ThreadingHTTPServer):
    def __init__(self, address, gateway):
        self.gateway = gateway
        self.connections = threading.BoundedSemaphore(16)
        super().__init__(address, Handler)
        self.host = "%s:%s" % self.server_address
        gateway.url = "http://" + self.host

    def verify_request(self, request, address):
        return private(address[0]) or ipaddress.IPv4Address(address[0]).is_loopback

    def process_request(self, request, address):
        if not self.connections.acquire(False):
            return self.shutdown_request(request)
        try:
            super().process_request(request, address)
        except Exception:
            self.connections.release()
            raise

    def process_request_thread(self, request, address):
        try:
            super().process_request_thread(request, address)
        finally:
            self.connections.release()

    def handle_error(self, *args):
        pass


class Handler(BaseHTTPRequestHandler):
    timeout = 10

    def log_message(self, *args):
        pass

    def send_error(self, code, *args):
        self.send({}, code)

    def send(self, data, status=200, mime="application/json"):
        if not isinstance(data, bytes):
            data = json.dumps(data, allow_nan=False).encode()
        self.send_response_only(status)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header("Content-Security-Policy", "default-src 'none'; frame-ancestors 'none'")
        self.send_header("Connection", "close")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(data)

    def body(self):
        lengths = self.headers.get_all("Content-Length", [])
        require(len(lengths) == 1 and self.headers.get_content_type() == "application/json")
        length = int(lengths[0])
        require(0 < length <= 2048)
        data = json.loads(self.rfile.read(length))
        require(isinstance(data, dict))
        return data

    def dispatch(self):
        g = self.server.gateway
        try:
            if (self.headers.get_all("Host") != [self.server.host]
                    or any(k.lower().startswith(("sec-fetch-", "x-forwarded-")) or k.lower() in
                           {"origin", "referer", "forwarded", "transfer-encoding", "cookie"}
                           for k in self.headers)
                    or not self.path.startswith("/tv/") or len(self.path) > 512):
                return self.send({}, 403)
            if not g.allow(g.requests, 600):
                return self.send({}, 429)
            if self.command == "POST" and self.path == "/tv/pair":
                if not g.allow(g.pair_requests, 12):
                    return self.send({}, 429)
                result = g.pair(self.body())
                return self.send(result or {}, 200 if result else 403)
            if not g.authorized(self.headers):
                return self.send({}, 401)
            if self.command == "POST":
                if self.path not in ("/tv/progress", "/tv/save"):
                    return self.send({}, 404)
                body = self.body()
                ident = body["id"]
                with g.lock:
                    require(g.authorized(self.headers) and ident in g.app.library)
                    if self.path == "/tv/save":
                        saved = ident not in g.app.store.all("saved")
                        g.app.action("save", dict(id=ident, saved=saved))
                        result = dict(ok=True, saved=saved)
                    else:
                        require(type(body["done"]) is bool and all(type(body[k]) in (int, float)
                                                                  for k in ("position", "duration")))
                        result = g.app.action("progress", body)
                return self.send(result)
            if self.path == "/tv/home":
                return self.send(g.home())
            match = re.fullmatch(r"/tv/segment/([a-f0-9]{32})/([0-9]{1,6})\.ts", self.path)
            if match:
                require(g.encoder.acquire(timeout=12))
                try:
                    playback = g.playback
                    require(playback and playback.key == match[1] and g.authorized(self.headers))
                    data = playback.segment(g.app.library[playback.ident], int(match[2]))
                finally:
                    g.encoder.release()
                return self.send(data, mime="video/mp2t")
            path, _, query = self.path.partition("?")
            match = re.fullmatch(r"/tv/(probe|image|play)/([a-f0-9]{32})", path)
            if not match or match[2] not in g.app.library:
                return self.send({}, 404)
            route, ident = match.groups()
            entry = g.app.library[ident]
            if route == "image":
                img = g.app.picture(entry, False)
                return self.send(img, mime="image/png" if img.startswith(b"\x89") else
                                 "image/webp" if img.startswith(b"RIFF") else "image/jpeg")
            require(g.probes.acquire(timeout=2))
            try:
                with media.opened(entry):
                    info = g.app.probe(ident, entry["mtime"], entry["size"])
            finally:
                g.probes.release()
            if route == "probe":
                return self.send(info)
            playback = Playback(entry, info, query)
            with g.lock:
                require(g.authorized(self.headers))
                # A HEAD or retry of the same playlist must leave outstanding
                # segment URLs valid.
                if g.playback and g.playback.selection == playback.selection:
                    playback = g.playback
                else:
                    g.playback = playback
            return self.send(playback.playlist(), mime="application/vnd.apple.mpegurl")
        except (Hold, KeyError, TypeError, ValueError, OverflowError):
            self.send({}, 400)
        except Exception:
            self.send({}, 503)

    do_HEAD = do_GET = do_POST = dispatch


def start(app):
    gateway = Gateway(app)
    host = os.getenv("CUEHOUSE_TV_HOST")
    if host:
        require(private(host), "TV requires a private IPv4 address")
        gateway.server = Listener((host, 19250), gateway)
        threading.Thread(target=gateway.server.serve_forever, daemon=True).start()
    return gateway
