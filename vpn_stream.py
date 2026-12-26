"""HTTPS for Cuehouse's separate streaming section. Runs unprivileged inside a VPN network namespace."""
import http.client
import ipaddress
import json
import os
import re
import socket
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
from pathlib import Path

from sources import _address, _public
from services import require, Hold, label
from streams import FEED_LIMIT

RANGE = re.compile(r"bytes=(?:\d{1,16}-\d{0,16}|-\d{1,16})")
DEVICE = os.getenv("CUEHOUSE_VPN_DEVICE", "tun0")
MAX_VIDEO = 256 * 1024**3


def _connect(ip, timeout):
    require(ip.version == 4 and _public(ip), "Public IPv4 required")
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        sock.settimeout(timeout)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_BINDTODEVICE, DEVICE.encode() + b"\0")
        sock.connect((str(ip), 443))
        return sock
    except BaseException:
        sock.close()
        raise


def _https(host, ips, timeout):
    def dial(address, timeout, source_address=None):
        deadline = time.monotonic() + timeout
        for ip in ips:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            try:
                return _connect(ip, remaining)
            except OSError:
                continue
        raise ConnectionError

    con = http.client.HTTPSConnection(host, 443, timeout=timeout)
    con._create_connection = dial
    return con


def _resolve(host, timeout):
    try:
        ips = [ipaddress.ip_address(host)]
    except ValueError:
        # No libc resolver or host DNS. The bootstrap address uses the same pinned interface.
        with closing(_https("cloudflare-dns.com", [ipaddress.ip_address("1.1.1.1")], timeout)) as c:
            c.request("GET", "/dns-query?name=" + host + "&type=A", headers={"Accept": "application/dns-json"})
            with c.getresponse() as response:
                require(response.status == 200)
                body = json.loads(response.read(32768))
                require(body.get("Status") == 0 and not body.get("TC"))
                ips = [ipaddress.ip_address(row["data"]) for row in body["Answer"] if row["type"] == 1]
    require(ips and all(ip.version == 4 and _public(ip) for ip in ips))
    return ips


@contextmanager
def request(url, byte_range=None, body=None, timeout=8):
    p = _address(url)
    headers = {"Accept-Encoding": "identity", "User-Agent": "Cuehouse/1"}
    if byte_range:
        require(RANGE.fullmatch(byte_range))
        headers["Range"] = byte_range
    if body:
        headers.update({"Content-Type": "application/json", "Accept": "application/json"})
    path = (p.path or "/") + ("?" + p.query if p.query else "")
    with closing(_https(p.hostname, _resolve(p.hostname, timeout), timeout)) as c:
        c.request("POST" if body else "GET", path, body=body, headers=headers)
        with c.getresponse() as response:
            yield response


def load_sites():
    """Only the reader operator can configure page addresses."""
    try:
        raw = Path(__file__).with_name("sites.json").read_text(encoding="utf-8")
    except FileNotFoundError:
        return []
    rows = json.loads(raw)
    require(isinstance(rows, list) and len(rows) <= 20)
    sites = []
    seen = set()
    for row in rows:
        require(isinstance(row, list) and len(row) == 3)
        name, kind, url = row
        require(isinstance(name, str) and 0 < len(name.strip()) <= 48 and label(name) == name)
        require(kind in ("Anime", "Movies"))
        parsed = _address(url)
        require(len(url) <= 256 and "?" not in url and url not in seen)
        seen.add(url)
        sites.append(dict(name=name, kind=kind, address=url, domain=parsed.hostname,
                          status="untested", ms=None, code=None))
    return sites


def check_site(site):
    url = site["address"]
    start = time.monotonic()
    try:
        with request(url, timeout=4) as response:
            code = response.status
            status = "restricted" if code in (401, 403, 429, 451) else "unavailable"
            if 300 <= code < 400:
                status = "redirect"
            elif code == 200 and response.headers.get_content_type() == "text/html":
                sample = response.read(32768).lower()
                if any(s in sample for s in (b"just a moment...", b"access denied", b"verify you are human")):
                    status = "restricted"
                elif any(s in sample for s in (b"website has been stopped", b"domain is for sale",
                                                b"domain has expired", b"domain is parked")):
                    status = "unavailable"
                elif re.search(rb"<title\b[^>]*>\s*[^\s<]", sample):
                    status = "responded"
    except TimeoutError:
        status, code = "timeout", None
    except (OSError, ValueError, KeyError, Hold, http.client.HTTPException):
        status, code = "unavailable", None
    return dict(site, status=status, code=code, ms=round(1000 * (time.monotonic() - start)))


def anime(query):
    require(isinstance(query, str) and 2 <= len(query.strip()) <= 120 and label(query) == query)
    document = """query ($q: String!) {
      Page(perPage: 6) { media(search: $q, type: ANIME, isAdult: false) {
        title { english romaji } seasonYear streamingEpisodes { site }
      } }
    }"""
    body = json.dumps({"query": document, "variables": {"q": query.strip()}}).encode()
    with request("https://graphql.anilist.co/", body=body) as response:
        require(response.status == 200)
        results = json.loads(response.read(512 * 1024))["data"]["Page"]["media"]
    rows = []
    for item in results[:6]:
        title = item["title"]
        counts = {}
        for episode in item.get("streamingEpisodes") or []:
            name = label(episode.get("site"))
            if name and name != "Private entry":
                counts[name] = counts.get(name, 0) + 1
        rows.append(dict(title=label(title["english"] or title["romaji"]), year=item["seasonYear"],
                         providers=[dict(name=k, count=v) for k, v in counts.items()]))
    return rows


def video_meta(response, requested):
    require(response.status == (206 if requested else 200))
    require(response.headers.get_content_type() == "video/mp4")
    require(response.getheader("Content-Encoding", "identity") == "identity")
    size = response.length
    require(isinstance(size, int) and 0 < size <= MAX_VIDEO)
    content_range = None
    if requested:
        content_range = response.getheader("Content-Range", "")
        match = re.fullmatch(r"bytes (\d{1,16})-(\d{1,16})/(\d{1,16})", content_range)
        require(match)
        first, last, total = map(int, match.groups())
        require(0 <= first <= last < total <= MAX_VIDEO and last - first + 1 == size)
        start, end = requested[6:].split("-")
        require(first == (int(start) if start else max(0, total - int(end))))
        require(last == (min(total - 1, int(end)) if start and end else total - 1))
    return dict(size=size, span=content_range)


def send(sock, data):
    sock.sendall(json.dumps(data, allow_nan=False).encode() + b"\n")


def serve(sock):
    # One socket-activated process per request. No TCP listener or proxy URL is exposed.
    sock.settimeout(30)
    sent = False
    try:
        with sock.makefile("rb") as file:
            payload = json.loads(file.readline(16384))
        op = payload["op"]
        require(DEVICE and DEVICE != "lo" and socket.if_nametoindex(DEVICE))
        if op in ("status", "sites"):
            if op == "status":
                _resolve("example.com", 2)
            try:
                sites = load_sites()
            except (Hold, ValueError, OSError):
                return send(sock, {"vpn": True, "sites": [], "directory_error": True})
            if op == "sites":
                with ThreadPoolExecutor(max_workers=5) as pool:
                    sites = list(pool.map(check_site, sites))
            return send(sock, {"vpn": True, "sites": sites})
        if op == "anime":
            return send(sock, {"rows": anime(payload["query"])})
        require(op in ("feed", "video"))
        span = payload.get("span") if op == "video" else None
        require(span is None or RANGE.fullmatch(span))
        with request(payload["url"], span) as response:
            if op == "feed":
                require(response.status == 200 and response.getheader("Content-Encoding", "identity") == "identity")
                data = response.read(FEED_LIMIT + 1)
                require(0 < len(data) <= FEED_LIMIT)
                send(sock, {"size": len(data)})
                sent = True
                sock.sendall(data)
                return
            meta = video_meta(response, span)
            send(sock, meta)
            sent = True
            if not payload.get("head"):
                while chunk := response.read1(131072):
                    sock.sendall(chunk)
    except Exception:
        if not sent:
            try:
                send(sock, {"error": True})
            except OSError:
                pass


if __name__ == "__main__":
    if os.getuid() == 0:
        raise SystemExit("Run the VPN reader as an unprivileged account.")
    with socket.socket(fileno=0) as client:
        serve(client)
