"""Expose only the entries of a selected HTTPS video playlist through the home VPN."""
from collections import OrderedDict
import re
import threading
import time
from urllib.parse import urljoin, urlsplit

from services import Hold, key, require
from sources import _address
import stream_client

PLAYLIST = "application/vnd.apple.mpegurl"
LIMIT = 1024 * 1024
MAX_BYTES = 32 * 1024 * 1024
EXPIRED = "The stream expired. Check sources again."
URI = re.compile(r'(?<=[,:])URI="([^"\r\n]+)"(?=,|$)')
# Keep a narrow VOD subset. Never pass redirects, content steering, client data,
# variable substitution or unknown URL-bearing extensions through to the browser.
TAGS = {
    "#EXTM3U", "#EXTINF", "#EXT-X-TARGETDURATION", "#EXT-X-INDEPENDENT-SEGMENTS",
    "#EXT-X-VERSION", "#EXT-X-STREAM-INF", "#EXT-X-MEDIA", "#EXT-X-MEDIA-SEQUENCE",
    "#EXT-X-DISCONTINUITY", "#EXT-X-DISCONTINUITY-SEQUENCE", "#EXT-X-PLAYLIST-TYPE",
    "#EXT-X-MAP", "#EXT-X-KEY", "#EXT-X-ENDLIST", "#EXT-X-START", "#EXT-X-GAP",
}
_lock = threading.Lock()
_sessions = OrderedDict()


def _remember(ident, origin, entries):
    with _lock:
        now = time.monotonic()
        while _sessions and next(iter(_sessions.values()))[0] < now:
            _sessions.popitem(last=False)
        old = _sessions.pop(ident, None)
        routes = old[2] if old and old[1] == origin else {}
        require(len(routes.keys() | entries.keys()) <= 12000)
        routes.update(entries)
        _sessions[ident] = (now + 1200, origin, routes)
        while len(_sessions) > 32:
            _sessions.popitem(last=False)


def _route(ident, origin, token):
    with _lock:
        now = time.monotonic()
        session = _sessions.get(ident)
        require(session and session[0] >= now and session[1] == origin and token in session[2], EXPIRED)
        _sessions[ident] = (now + 1200, origin, session[2])
        _sessions.move_to_end(ident)
        return session[2][token]


def _playlist(ident, origin, url, depth):
    require(depth <= 2)
    data = stream_client.read_feed(url, LIMIT)
    try:
        lines = data.decode("utf-8-sig").splitlines()
    except UnicodeError:
        raise Hold("Expected a video playlist.") from None
    require(1 < len(lines) <= 9000 and lines[0] == "#EXTM3U")
    host = _address(origin).hostname
    entries, out, variants = {}, [], []

    def link(value, nested):
        require(len(value) <= 4096 and not re.search(r'[\x00-\x20\\#"{}]', value))
        dest = urljoin(url, value)
        require(_address(dest).hostname == host, "This playlist needs a different host.")
        token = key((ident, dest, nested)) + (".m3u8" if nested else ".bin")
        entries[token] = (dest, nested, depth + 1)
        return f"/hls/{ident}/{token}"

    expect = None
    count = 0
    for line in lines:
        line = line.strip()
        if not line:
            continue
        if line.startswith("#"):
            tag = line.partition(":")[0]
            if tag not in TAGS:
                require(not line.upper().startswith("#EXT"))
                continue
            require(not re.search(r'[\x00-\x1f{}]', line) and len(line) <= 8192)
            if tag in ("#EXT-X-STREAM-INF", "#EXTINF"):
                require(expect is None)
                expect = tag == "#EXT-X-STREAM-INF"
            if tag == "#EXT-X-KEY":
                require(line.startswith(("#EXT-X-KEY:METHOD=NONE", "#EXT-X-KEY:METHOD=AES-128,"))
                        and "KEYFORMAT" not in line, "Unsupported playback format.")
            if "URI" in line.upper():
                require(tag in ("#EXT-X-KEY", "#EXT-X-MEDIA", "#EXT-X-MAP") and
                        len(URI.findall(line)) == 1 and "URI" not in URI.sub("", line).upper())
                line = URI.sub(lambda m: 'URI="' + link(m[1], tag == "#EXT-X-MEDIA") + '"', line)
            require("://" not in line and not re.search(r'(?i)(?:^|[,:])\s*(?:[A-Z-]+-)?URI\s*=\s*[^"]', line))
            out.append(line)
        else:
            require(expect is not None)
            out.append(link(line, expect))
            if expect:
                variants.append(urljoin(url, line))
            else:
                count += 1
            expect = None
    require(expect is None and bool(variants) != bool(count))
    _remember(ident, origin, entries)
    return ("\n".join(out) + "\n").encode(), variants


def check_playlist(ident, address):
    """Check the first media segment too. Some working playlists return tiny error bodies."""
    playlist, variants = _playlist(ident, address, address, 0)
    if variants:
        playlist, nested = _playlist(ident, address, variants[0], 1)
        require(not nested)
    token = next(line for line in playlist.decode().splitlines() if line.startswith("/hls/")).rsplit("/", 1)[1]
    url, nested, _ = _route(ident, address, token)
    require(not nested)
    with stream_client.channel("segment", url=url) as (meta, source):
        size = meta.get("size")
        require(type(size) is int and 188 <= size <= MAX_BYTES)
        sample = source.read(188)
        require(len(sample) == 188 and not sample.lstrip().lower().startswith((b"<html", b"<!doctype", b'{"')))


def serve(handler, streams, ident, token):
    origin = streams.resolve(ident)
    caption = re.fullmatch(r"caption-([0-9]{1,2})\.vtt", token)
    if caption:
        url = streams.indexes.caption(ident, int(caption[1]))
        require(_address(url).hostname == _address(origin).hostname)
        body = stream_client.read_feed(url, LIMIT)
        try:
            text = body.decode("utf-8-sig")
        except UnicodeError:
            raise Hold("Invalid subtitle encoding.") from None
        require(text.startswith("WEBVTT") and "\0" not in text and
                re.search(r"(?m)^(?:\d+:)?\d\d:\d\d\.\d{3}[ \t]+-->[ \t]+\d", text),
                "No timed subtitles in this track.")
        return handler.send(body, "text/vtt; charset=utf-8")
    require(urlsplit(origin).path.lower().endswith(".m3u8"), EXPIRED)
    if token == "master.m3u8":
        url, nested, depth = origin, True, 0
    else:
        url, nested, depth = _route(ident, origin, token)
    if nested:
        body, _ = _playlist(ident, origin, url, depth)
        return handler.send(body, PLAYLIST)
    with stream_client.channel("segment", url=url) as (meta, source):
        size = meta.get("size")
        require(type(size) is int and 0 < size <= MAX_BYTES)
        handler.headers_for(200, "application/octet-stream", size)
        if handler.command != "HEAD":
            while data := source.read1(131072):
                handler.wfile.write(data)
