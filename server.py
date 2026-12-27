import json
import mimetypes
import os
import re
import secrets
import select
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import media
import episode_guide
import audiobooks
import tv
import tv_hls
import core
import hls_relay
import stream_client
import subtitles
from cuehouse import Cuehouse
from services import Hold, require

STATIC = Path(__file__).parent / "static"
ASSETS = {"/" + p.relative_to(STATIC).as_posix(): p for p in STATIC.rglob("*") if p.is_file()}
ASSETS["/"] = STATIC / "index.html"


def byte_range(value, size):
    match = re.fullmatch(r"bytes=(\d*)-(\d*)", value)
    if not match or not any(match.groups()):
        raise ValueError
    a, b = match.groups()
    start = int(a) if a else max(0, size - int(b))
    end = min(size - 1, int(b)) if a and b else size - 1
    if start > end:
        raise ValueError
    return start, end


def access_host(bind):
    """Allow one HTTPS host behind a local, Access-validating tunnel only."""
    host = os.getenv("CUEHOUSE_ACCESS_HOST", "").lower()
    if not host:
        return None
    label = r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"
    if (bind != "127.0.0.1" or len(host) > 253 or not re.fullmatch(rf"(?:{label}\.)+[a-z]{{2,63}}", host)
            or host.endswith(".localhost")):
        raise ValueError("CUEHOUSE_ACCESS_HOST requires one DNS hostname and HOST=127.0.0.1")
    return host


class Server(ThreadingHTTPServer):
    request_queue_size = 64

    def __init__(self, address, app):
        self.app = app
        self.phone = tv_hls.PhoneSessions()
        self.access_host = access_host(address[0])
        super().__init__(address, Handler)
        self.hosts = {f"{host}:{port}" for host in ("localhost", "cuehouse.localhost", "127.0.0.1", "[::1]")
                      for port in (self.server_port, 19248)}

    def handle_error(self, *args):
        pass  # Never log request targets, filesystem names or upstream bodies.


class Handler(BaseHTTPRequestHandler):
    timeout = 60
    server_version = "Cuehouse"
    sys_version = ""

    def log_message(self, *args):
        pass

    def headers_for(self, status, mime, length, headers=None):
        self.sent = True
        self.send_response(status)
        self.send_header("Content-Type", mime)
        artwork = self.path.startswith(("/episode-art/", "/image/", "/anime-cover/", "/screen-cover/", "/title-art/")) and mime.startswith("image/")
        self.send_header("Cache-Control", "private, max-age=86400" if artwork else "no-store")
        if self.server.access_host and self.headers.get("Host") == self.server.access_host:
            self.send_header("Strict-Transport-Security", "max-age=31536000")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header("Content-Security-Policy", "default-src 'self'; object-src 'none'; "
                         "base-uri 'none'; frame-src 'none'; frame-ancestors 'none'; form-action 'self'; "
                         "connect-src 'self'; media-src 'self' blob:")
        if length is not None:
            self.send_header("Content-Length", str(length))
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.end_headers()

    def send(self, payload, mime="application/json", status=200):
        if mime == "application/json":
            payload = json.dumps(payload, allow_nan=False).encode()
        self.headers_for(status, mime, len(payload))
        if self.command != "HEAD":
            self.wfile.write(payload)

    def request_ok(self):
        host = self.headers.get("Host")
        origin = self.headers.get("Origin")
        if len(self.headers.get_all("Host", [])) != 1 or len(self.headers.get_all("Origin", [])) > 1:
            return False
        remote = self.server.access_host is not None and host == self.server.access_host
        if remote:
            # cloudflared verifies the JWT signature, issuer and application audience
            # before proxying to loopback. Never derive the origin from forwarded host headers.
            if (self.client_address[0] != "127.0.0.1"
                    or self.headers.get_all("X-Forwarded-Proto") != ["https"]
                    or not self.headers.get("Cf-Access-Jwt-Assertion", "").strip()):
                return False
        elif host not in self.server.hosts:
            return False
        # A Google sign-in redirect may arrive without user activation. Only
        # the HTML shell can be opened from a different site, never API or media.
        launcher = (self.command == "GET" and self.path == "/" and not origin
                    and self.headers.get("Sec-Fetch-Dest") == "document"
                    and self.headers.get("Sec-Fetch-Mode") == "navigate"
                    and (remote or self.headers.get("Sec-Fetch-User") == "?1"))
        expected = ("https://" if remote else "http://") + host
        return ((launcher or self.headers.get("Sec-Fetch-Site", "none") in ("none", "same-origin"))
                and (origin == expected or (not origin and self.command != "POST")))

    def dispatch(self):
        self.sent = False
        try:
            app = self.server.app
            u = urllib.parse.urlsplit(self.path)
            path = u.path
            if not self.request_ok() or u.netloc or u.scheme:
                return self.send({}, status=403)
            if self.command == "POST":
                if (not path.startswith("/api/") or self.headers.get_content_type() != "application/json"
                        or not secrets.compare_digest(self.headers.get("X-Cuehouse", ""), app.token)):
                    return self.send({}, status=403)
                length = int(self.headers["Content-Length"])
                require(0 < length <= 8192, "Invalid request")
                body = json.loads(self.rfile.read(length))
                require(isinstance(body, dict), "Send a JSON object.")
                return self.send(app.action(path[5:], body))
            if path == "/api/books" or path.startswith("/listen/"):
                return audiobooks.serve(self, app, path, urllib.parse.parse_qs(u.query))
            if path in ASSETS:
                asset = ASSETS[path]
                return self.send(asset.read_bytes(), mimetypes.guess_type(asset)[0] or "application/octet-stream")
            if path == "/healthz":
                return self.send(dict(ok=True, scanned=app.scanned, policy="blood" if core.active() else "python"))
            if path == "/api/home":
                return self.send(app.home())
            if path == "/api/streams":
                return self.send(app.stream_list())
            if path == "/api/stream_status":
                return self.send(app.directory.status())
            cover = re.fullmatch(r"/anime-cover/([A-Za-z0-9_-]+\.(?:jpg|jpeg|png|webp))", path)
            if cover:
                return self.send(*app.directory.poster(cover[1]))
            cover = re.fullmatch(r"/title-art/([0-9a-f]{32})", path)
            if cover:
                return self.send(*app.directory.title_art(cover[1]))
            cover = re.fullmatch(r"/screen-cover/([0-9a-f]{32})", path)
            if cover:
                return self.send(*app.directory.screen_poster(cover[1]))
            hls = re.fullmatch(r"/hls/([0-9a-f]{32})/(master\.m3u8|caption-[0-9]{1,2}\.vtt|[0-9a-f]{32}\.(?:bin|m3u8))", path)
            if hls:
                return hls_relay.serve(self, app.streams, hls[1], hls[2])
            track = re.fullmatch(r"/subtitle/([0-9a-f]{32})\.vtt", path)
            if track:
                return self.send(subtitles.track(track[1]), "text/vtt; charset=utf-8")
            still = re.fullmatch(r"/episode-art/([0-9a-f]{32})", path)
            if still:
                return self.send(*episode_guide.still(still[1]))
            if path == "/watch/sample":
                return stream_client.video(self, "https://developer.mozilla.org/shared-assets/videos/flower.mp4")
            remote = re.fullmatch(r"/watch/([0-9a-f]{32})", path)
            if remote:
                address = app.streams.resolve(remote[1])
                if u.query.startswith("compat="):
                    require(re.fullmatch(r"compat=[0-9]{1,6}(?:[.][0-9]+)?", u.query), "Invalid start")
                    start = float(u.query[7:])
                    require(start <= 604800 and not address.split("?")[0].lower().endswith(".m3u8"))
                    require(media.SLOTS.acquire(timeout=0.2), "Both players are busy")
                    try:
                        with stream_client.encoder_input(address) as reader:
                            return self.stream(reader, start, False, None, None)
                    finally:
                        media.SLOTS.release()
                return stream_client.video(self, address)
            if path == "/api/queue":
                return self.send(app.queue())
            if path == "/api/requests":
                return self.send(app.requests.list())
            if path == "/api/catalog":
                return self.send([{"id": row["id"], "title": row["title"], "kind": row["kind"],
                                   "year": row["year"], "episode": row["episode"]}
                                  for row in app.library.values()])
            phone = re.fullmatch(r"/phone/([0-9a-f]{32})/(index[.]m3u8|[0-9]{1,6}[.]ts)", path)
            if phone:
                entry = app.library.get(phone[1])
                require(entry and re.fullmatch(r"(?:audio=\d{1,3})?(?:&?subtitle=\d{1,3})?", u.query),
                        "Check the library item or tracks.")
                info = app.probe(phone[1], entry["mtime"], entry["size"])
                player = self.server.phone.get(entry, info, u.query)
                if phone[2] == "index.m3u8":
                    suffix = "?" + u.query if u.query else ""
                    playlist = player.playlist().decode().replace(f"/tv/segment/{player.key}/", "")
                    return self.send(playlist.replace(".ts\n", ".ts" + suffix + "\n").encode(),
                                     "application/vnd.apple.mpegurl")
                return self.send(player.segment(entry, int(phone[2][:-3])), "video/mp2t")
            match = re.fullmatch(r"/(api/probe|image|frame|play|stream|captions|download)/([0-9a-f]{32})", path)
            if not match or match[2] not in app.library:
                return self.send({}, status=404)
            entry = app.library[match[2]]
            if match[1] == "image":
                img = app.picture(entry, u.query == "wide")
                return self.send(img, "image/png" if img.startswith(b"\x89") else
                                 "image/webp" if img.startswith(b"RIFF") else "image/jpeg")
            if match[1] == "frame":
                require(re.fullmatch(r"at=[0-9]{1,6}", u.query), "Invalid time")
                at = int(u.query[3:])
                # Stale hover requests should never queue behind a seek or occupy a playback slot.
                require(media.PREVIEW.acquire(False), "Preview busy")
                try:
                    info = app.probe(match[2], entry["mtime"], entry["size"])
                    require(at < info["duration"], "Invalid time")
                    frame = media.frame(entry, at)
                finally:
                    media.PREVIEW.release()
                return self.send(frame, "image/jpeg")
            info = app.probe(match[2], entry["mtime"], entry["size"])
            if match[1] == "api/probe":
                return self.send(info)
            if match[1] == "captions":
                return self.send(media.captions(entry, info, u.query), "text/vtt; charset=utf-8")
            with media.opened(entry) as f:
                if match[1] == "download":
                    title = " ".join(filter(None, (entry["title"], entry["episode"])))
                    name = re.sub(r"[^\w .-]", "", title[:120]).strip(". ") or "Cuehouse"
                    return self.direct(f, entry["size"], name + entry["path"].suffix.lower())
                if match[1] == "play":
                    require(info["direct"], "Use compatible streaming")
                    return self.direct(f, entry["size"])
                params = urllib.parse.parse_qs(u.query, keep_blank_values=True)
                start = float(params.get("start", [0])[0])
                require(0 <= start <= info["duration"], "Invalid time")
                audio = media.audio_index(info, params.get("audio"))
                height = None
                if "height" in params:
                    require(params["height"] in (["360"], ["480"], ["720"], ["1080"]), "Invalid video height.")
                    height = int(params["height"][0])
                    require(height < (info.get("height") or 0), "Choose a smaller video size.")
                subtitle = None
                if "portable" in params:
                    subtitle = next((s["index"] for s in info["subtitles"]
                                     if s["language"] in ("en", "eng") and "Signs" not in s["label"]
                                     and "Forced" not in s["label"]), None)
                # A rapid seek may reach us while the last encoder is being reaped.
                require(media.SLOTS.acquire(timeout=0.2), "Both players are busy")
                try:
                    return self.stream(f, start, info["copy"] and "encode" not in params, audio, height, subtitle)
                finally:
                    media.SLOTS.release()
        except Hold as exc:
            if not self.sent:
                self.send(dict(error=str(exc)), status=409)
        except Exception:
            if not self.sent:
                self.send(dict(error="Unavailable · check the service or file and try again"), status=502)

    do_HEAD = do_POST = do_GET = dispatch

    def direct(self, f, size, filename=None, mime="video/mp4"):
        value = self.headers.get("Range")
        try:
            a, b = byte_range(value, size) if value else (0, size - 1)
        except ValueError:
            return self.headers_for(416, mime, 0, {"Content-Range": f"bytes */{size}"})
        headers = {"Accept-Ranges": "bytes"}
        if value:
            headers["Content-Range"] = f"bytes {a}-{b}/{size}"
        remaining = b - a + 1
        if filename:
            headers["Content-Disposition"] = "attachment; filename*=UTF-8''" + urllib.parse.quote(filename)
        self.headers_for(206 if value else 200, "application/octet-stream" if filename else mime,
                         remaining, headers)
        if self.command != "HEAD":
            f.seek(a)
            while remaining:
                chunk = f.read(min(262144, remaining))
                if not chunk:
                    break
                self.wfile.write(chunk)
                remaining -= len(chunk)

    def stream(self, f, start, copy, audio, height, subtitle=None):
        self.headers_for(200, "video/mp4", None)
        if self.command == "HEAD":
            return
        proc = media.stream(f, start, copy, audio, height, subtitle)
        try:
            # A seek can close the browser socket before FFmpeg emits even its
            # first fragment. Watch both descriptors so the next seek has a slot.
            ready = select.poll()
            ready.register(self.connection, select.POLLRDHUP)
            ready.register(proc.stdout, select.POLLIN)
            while events := ready.poll(self.timeout * 1000):
                if any(fd == self.connection.fileno() for fd, _ in events):
                    return
                data = proc.stdout.read1(65536)
                if not data:
                    return
                self.wfile.write(data)
        finally:
            proc.kill()
            proc.wait()
            proc.stdout.close()


if __name__ == "__main__":
    os.umask(0o077)
    app = Cuehouse()
    server = Server((os.getenv("HOST", "127.0.0.1"), int(os.getenv("PORT", "19248"))), app)
    app.tv = tv.start(app)
    app.run()
    server.serve_forever()
