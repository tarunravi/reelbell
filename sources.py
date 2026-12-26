"""Direct user-supplied feeds. Source records and offer routes stay on the server."""
import base64
import http.client
import ipaddress
import re
import secrets
import socket
import ssl
import threading
import time
import urllib.parse as url
import xml.etree.ElementTree as xml
from itertools import islice

from services import Hold, key, label, require

FEED_LIMIT = 4 * 1024**2
TORRENT_LIMIT = 8 * 1024**2
ADDRESS_ERROR = "Use a public HTTPS feed URL without user info, fragments or a custom port."
PRIVATE_ERROR = "Only public HTTPS addresses are supported. Check the source URL and DNS."
TORRENT_TYPES = {"application/x-bittorrent", "application/bittorrent"}


def _public(ip):
    # Reject non-routable, tunneled and translation addresses before connecting.
    return (ip.is_global and not ip.is_multicast and not ip.is_reserved
            and (ip.version == 4 or not (ip.ipv4_mapped or ip.sixtofour or ip.teredo
                                         or ip.is_site_local)))


def _address(value):
    require(isinstance(value, str) and 0 < len(value) <= 4096 and value.isascii()
            and not re.search(r"[\x00-\x20\x7f\\#]", value), ADDRESS_ERROR)
    try:
        parsed = url.urlsplit(value)
        host = parsed.hostname
        require(host and parsed.scheme == "https" and parsed.username is None
                and parsed.port in (None, 443) and "%" not in host and len(host) <= 253,
                ADDRESS_ERROR)
        try:
            ip = ipaddress.ip_address(host)
        except ValueError:
            require("." in host and not host.endswith((".local", ".localhost", ".internal", ".home.arpa"))
                    and all(re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", part)
                            for part in host.split(".")), ADDRESS_ERROR)
        else:
            require(_public(ip), PRIVATE_ERROR)
    except ValueError:
        raise Hold(ADDRESS_ERROR) from None
    return parsed


def _same_origin(source, link):
    endpoint = _address(source["url"])
    try:
        target = url.urljoin(source["url"].replace("{query}", ""), link)
    except (TypeError, ValueError):
        raise Hold("Invalid release link.") from None
    require(_address(target).hostname == endpoint.hostname,
            "The release is hosted outside this source. Choose a same-origin torrent.")
    return target


def _connect(address, timeout, source_address=None):
    # HTTPSConnection still checks the certificate against the original hostname.
    # Resolve once and dial a vetted sockaddr without a second hostname lookup.
    entries = socket.getaddrinfo(*address, type=socket.SOCK_STREAM)
    require(entries and all(_public(ipaddress.ip_address(e[4][0])) for e in entries), PRIVATE_ERROR)
    deadline = time.monotonic() + timeout
    for family, kind, proto, _, sockaddr in entries:
        with_timeout = deadline - time.monotonic()
        if with_timeout <= 0:
            raise TimeoutError
        try:
            sock = socket.socket(family, kind, proto)
        except OSError:
            continue
        try:
            sock.settimeout(with_timeout)
            sock.connect(sockaddr)
            return sock
        except OSError:
            sock.close()
    raise Hold("Could not connect. Check that the source is online.")


def _read(address, limit):
    parsed = _address(address)
    connection = http.client.HTTPSConnection(parsed.hostname, 443, timeout=12)
    connection._create_connection = _connect
    path = (parsed.path or "/") + ("?" + parsed.query if parsed.query else "")
    try:
        connection.request("GET", path, headers={"Accept-Encoding": "identity", "User-Agent": "Cuehouse/1"})
        with connection.getresponse() as response:
            code = response.status
            if 300 <= code < 400:
                raise Hold("This URL redirects. Enter the final HTTPS feed URL.")
            if code in (401, 403):
                raise Hold(f"Source refused access (HTTP {code}). Check the feed URL and API key.")
            if code == 429:
                raise Hold("Source rate limit reached. Wait before retrying.")
            require(code == 200, f"Source returned HTTP {code}. Check the feed endpoint.")
            require(response.getheader("Content-Encoding", "identity").lower() == "identity",
                    "The source did not return an uncompressed response.")
            require(response.length is None or response.length <= limit, "Source response is too large.")
            data = response.read(limit + 1)
            require(len(data) <= limit, "Source response is too large.")
            return data
    except TimeoutError:
        raise Hold("Source timed out. Retry in a few minutes.") from None
    except socket.gaierror:
        raise Hold("Could not resolve the source. Check the hostname.") from None
    except ssl.SSLError as error:
        if getattr(error, "reason", None) == "WRONG_VERSION_NUMBER":
            raise Hold("This address did not respond over HTTPS. Check the feed hostname and HTTPS endpoint.") from None
        raise Hold("The source TLS connection failed. Check its HTTPS certificate.") from None
    except (http.client.HTTPException, OSError, ValueError):
        raise Hold("Could not read the source. Check the URL and try again.") from None
    finally:
        connection.close()


def _endpoint(source, query):
    address = source["url"].replace("{query}", url.quote(query or "", safe=""))
    extra = {}
    if source["kind"] == "torznab":
        parsed = _address(address)
        params = [(k, v) for k, v in url.parse_qsl(parsed.query, keep_blank_values=True)
                  if k.lower() not in ("t", "q", "offset", "limit")]
        address = parsed._replace(query=url.urlencode(params)).geturl()
        extra.update(t="search", limit=100)
        if query:
            extra["q"] = query
    if source.get("apiKey"):
        extra["apikey"] = source["apiKey"]
    if not extra:
        return address
    return address + ("&" if "?" in address else "?") + url.urlencode(extra)


def _entries(body, kind):
    try:
        text = body.decode("utf-8-sig")
        require("\x00" not in text and not re.search(r"<!DOCTYPE|<!ENTITY", text, re.I),
                "This feed contains an unsupported document declaration.")
        root = xml.fromstring(text)
    except (xml.ParseError, UnicodeError, ValueError):
        raise Hold("Expected a UTF-8 RSS, Atom or Torznab feed. Check the URL.") from None
    tag = root.tag.split("}")[-1]
    if tag == "error":
        raise Hold("The source rejected this query. Check the API key and search settings.")
    if tag == "rss":
        channel = root.find("{*}channel")
        require(channel is not None, "RSS response is missing its channel.")
        items = channel.iterfind("{*}item")
    elif tag == "feed":
        items = root.iterfind("{*}entry")
    else:
        raise Hold("Expected RSS or Atom XML. Check that the URL points to a feed.")
    for item in islice(items, 500):
        fields = {e.tag.split("}")[-1].lower(): (e.text or "").strip() for e in item}
        fields.update({e.get("name", "").lower(): e.get("value") for e in item.findall("{*}attr")})
        enclosure = item.find("{*}enclosure")
        if enclosure is None:
            enclosure = item.find("{*}link[@rel='enclosure']")
        enc = {} if enclosure is None else enclosure.attrib
        alternate = item.find("{*}link")
        link = (enc.get("url") or enc.get("href") or fields.get("link")
                or (alternate.get("href") if alternate is not None else "") or "").strip()
        magnet = fields.get("magneturi") or fields.get("magneturl")
        info = fields.get("infohash")
        # Detail links are not metadata. Torznab may use an opaque download path.
        mime = enc.get("type", "").partition(";")[0].lower()
        if (mime not in TORRENT_TYPES and not link.partition("?")[0].lower().endswith(".torrent")
                and not link.lower().startswith("magnet:") and (kind != "torznab" or magnet or info)):
            link = ""
        sizes = [fields.get("contentlength"), fields.get("size"), enc.get("length")]
        size = next((v for v in sizes if v and v.isdecimal() and v != "0"), None)
        yield dict(title=fields.get("title") or fields.get("filename"), link=link,
                   size=size, seeds=fields.get("seeders") or fields.get("seeds"),
                   magnet=magnet, infoHash=info)


def _magnet(link):
    """A single v1 exact topic is the only part retained from a magnet."""
    try:
        parsed = url.urlsplit(link)
        if (len(link) > 8192 or parsed.scheme != "magnet" or parsed.netloc or parsed.path
                or parsed.fragment or not link.lower().startswith("magnet:?")):
            return ""
        topics = [v for k, v in url.parse_qsl(parsed.query, keep_blank_values=True, max_num_fields=128)
                  if k.lower() == "xt"]
        if len(topics) != 1 or not topics[0].lower().startswith("urn:btih:"):
            return ""
        digest = topics[0][9:]
        if re.fullmatch("[A-Za-z2-7]{32}", digest):
            digest = base64.b32decode(digest.upper()).hex()
        if not re.fullmatch("[0-9a-fA-F]{40}", digest):
            return ""
        return "magnet:?xt=urn:btih:" + digest.lower()
    except ValueError:
        return ""


def _identity(source, title, size, route):
    return key((source["id"], source["revision"], title, size, route))


def _offer(source, raw):
    title = str(raw.get("title") or "").strip()
    if not title or label(title) != title or title == "Private entry":
        return
    try:
        size = int(raw.get("size") or 0)
        seeds = int(raw.get("seeds") or 0)
    except (TypeError, ValueError, OverflowError):
        return
    if not (0 <= size < 2**53 and 0 <= seeds < 2**31):
        return
    route = ""
    reason = raw.get("reason") or "No direct torrent metadata. Choose another release."
    if (raw.get("link") or "").lower().startswith("magnet:"):
        route = _magnet(raw["link"])
        reason = "A magnet must have exactly one v1 torrent hash."
    elif raw.get("link"):
        try:
            route = _same_origin(source, raw["link"])
        except Hold:
            reason = "A direct HTTPS torrent from the same source is required."
    if not route and raw.get("magnet"):
        route = _magnet(raw["magnet"])
    if not route and re.fullmatch(r"[0-9a-fA-F]{40}", raw.get("infoHash") or ""):
        route = "magnet:?xt=urn:btih:" + raw["infoHash"].lower()
    row = dict(id=_identity(source, title, size, route), title=title, source=source["name"],
               index=source["id"], size=size, seeds=seeds, route=route)
    if not route:
        row["reason"] = reason
    return row


class Sources:
    """Adapters yield raw entries from (source, query_or_none, read_same_origin)."""

    def __init__(self, store, adapters=None):
        self.store = store
        self.adapters = adapters or {}
        self.lock = threading.Lock()

    @staticmethod
    def _public(source):
        return {k: source[k] for k in ("id", "name", "kind", "enabled")}

    def list(self):
        return [self._public(s) for s in self.store.all("sources").values()]

    def get(self, ident):
        source = self.store.all("sources").get(ident)
        require(source, "Source not found. Refresh your sources.")
        return source

    def _save(self, body, old):
        name = body.get("name", old.get("name"))
        address = body.get("url", old.get("url"))
        kind = body.get("kind", old.get("kind", "rss"))
        enabled = body.get("enabled", old.get("enabled", True))
        require(isinstance(name, str) and 0 < len(name.strip()) <= 64 and label(name) == name
                and name != "Private entry", "Choose a short source name without credentials or URLs.")
        require(isinstance(kind, str) and kind in {"rss", "atom", "torznab", *self.adapters},
                "Choose an available feed type.")
        require(isinstance(enabled, bool), "Enabled must be true or false.")
        parsed = _address(address)
        require("{" not in address.replace("{query}", "") and "}" not in address.replace("{query}", ""),
                "Use {query} as the search placeholder.")
        # A key is never carried over when an endpoint changes.
        token = body.get("apiKey", old.get("apiKey", "") if address == old.get("url") else "")
        require(isinstance(token, str) and len(token) <= 1024 and not re.search(r"[\x00-\x1f]", token),
                "Check the source API key.")
        require(not token or not any(k.lower() == "apikey" for k, _ in url.parse_qsl(parsed.query)),
                "Supply the API key once, in the URL or the separate field.")
        rows = self.store.all("sources")
        for ident, row in rows.items():
            if ident != old.get("id"):
                require(row["name"].casefold() != name.strip().casefold(), "Source name already in use.")
                require(row["url"] != address, "This feed URL has already been added.")
        require(old or len(rows) < 64, "Remove an unused source before adding another.")
        source = dict(id=old.get("id") or secrets.token_hex(16), name=name.strip(), url=address,
                      kind=kind, enabled=enabled, apiKey=token, revision=secrets.token_hex(16))
        self.store.put("sources", source["id"], source)
        return self._public(source)

    def add(self, body):
        with self.lock:
            return self._save(body, {})

    def edit(self, ident, body):
        with self.lock:
            return self._save(body, self.get(ident))

    def remove(self, ident):
        with self.lock:
            self.get(ident)
            self.store.put("sources", ident, None)
        return {"ok": True}

    def _collect(self, ident, query=None, testing=False):
        source = self.get(ident)
        require(testing or source["enabled"], "Source disabled. Enable it before searching.")
        kind = source["kind"]
        if kind in self.adapters:
            def read(link):
                return _read(_same_origin(source, link), FEED_LIMIT)
            entries = self.adapters[kind](source, query, read)
        else:
            require(kind in {"rss", "atom", "torznab"}, "This source needs a supported feed URL.")
            entries = _entries(_read(_endpoint(source, query), FEED_LIMIT), kind)
        words = set()
        if query and kind in ("rss", "atom") and "{query}" not in source["url"]:
            words = set(re.findall(r"[^\W_]+", query.casefold()))
        offers = {}
        for raw in islice(entries, 500):
            row = _offer(source, raw)
            if row and all(word in row["title"].casefold() for word in words):
                offers.setdefault(row["id"], row)
        require(self.get(ident)["revision"] == source["revision"], "Source changed. Search again.")
        return list(offers.values())

    def feed(self, ident):
        return self._collect(ident)

    def search(self, ident, query):
        return self._collect(ident, query)

    def test(self, ident):
        return {"count": len(self._collect(ident, testing=True))}

    def validate(self, offer):
        source = self.get(offer["index"])
        require(source["enabled"], "Source disabled. Enable it before requesting a release.")
        route = offer.get("route")
        require(route and offer["id"] == _identity(source, offer["title"], offer["size"], route),
                "This release is no longer available. Search again.")
        if route.startswith("magnet:"):
            require(_magnet(route) == route, "Invalid magnet. Search again.")
        else:
            require(_same_origin(source, route) == route, "Invalid release link. Search again.")
        return source

    def fetch(self, offer):
        source = self.validate(offer)
        require(offer["route"].startswith("https://"), "Magnet releases require client metadata.")
        data = _read(offer["route"], TORRENT_LIMIT)
        require(self.get(offer["index"])["revision"] == source["revision"], "Source changed. Search again.")
        return data
