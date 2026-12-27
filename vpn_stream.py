"""HTTPS for Cuehouse's separate streaming section. Runs unprivileged inside a VPN network namespace."""
import html
import http.client
import ipaddress
import json
import os
import re
import socket
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
from datetime import datetime, timezone
from itertools import zip_longest
from pathlib import Path
from urllib.parse import quote

from sources import _address, _public
from services import require, Hold, key, label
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


COVER_BASE = "https://s4.anilist.co/file/anilistcdn/media/anime/cover/medium/"
COVER_FILE = re.compile(r"[A-Za-z0-9_-]{1,100}\.(?:jpg|jpeg|png|webp)")
COVER_LIMIT = 2 * 1024 * 1024


def cover(filename):
    require(isinstance(filename, str) and COVER_FILE.fullmatch(filename))
    return _picture(COVER_BASE + filename)


def _picture(url):
    with request(url) as response:
        require(response.status == 200 and response.getheader("Content-Encoding", "identity") == "identity")
        mime = response.headers.get_content_type()
        require(mime in ("image/jpeg", "image/png", "image/webp"))
        data = response.read(COVER_LIMIT + 1)
        require(0 < len(data) <= COVER_LIMIT)
        require((mime == "image/jpeg" and data.startswith(b"\xff\xd8\xff")) or
                (mime == "image/png" and data.startswith(b"\x89PNG\r\n\x1a\n")) or
                (mime == "image/webp" and data.startswith(b"RIFF") and data[8:12] == b"WEBP"))
        return data, mime


def plain(value, limit=140):
    if not isinstance(value, str):
        return ""
    text = re.sub(r"<[^>]*>", " ", html.unescape(value))
    return " ".join(text.split())[:limit]


def anime_row(item):
    adult = item.get("isAdult")
    if type(adult) is not bool or type(item.get("id")) is not int:
        return None
    names = item.get("title") or {}
    titles = [names.get(key) for key in ("english", "romaji", "native")] + (item.get("synonyms") or [])
    titles = list(dict.fromkeys(filter(None, map(plain, titles))))
    if not titles:
        return None
    address = (item.get("coverImage") or {}).get("large") or ""
    filename = address.removeprefix(COVER_BASE)
    poster = "/anime-cover/" + filename if address.startswith(COVER_BASE) and COVER_FILE.fullmatch(filename) else ""
    status = item.get("status")
    total = item.get("episodes")
    upcoming = item.get("nextAiringEpisode") or {}
    next_episode = upcoming.get("episode")
    # An announced total is not a count of episodes released or playable.
    aired = None
    if status == "FINISHED":
        aired = total
    elif status == "NOT_YET_RELEASED":
        aired = 0
    elif status == "RELEASING" and isinstance(next_episode, int) and next_episode > 0:
        aired = min(next_episode - 1, total) if total else next_episode - 1
    counts = {}
    for episode in item.get("streamingEpisodes") or []:
        name = label(episode.get("site"))
        if name and name != "Private entry":
            counts[name] = counts.get(name, 0) + 1
    return dict(id=item["id"], adult=adult, title=titles[0], aliases=titles[1:6], poster=poster,
                year=item.get("seasonYear") or (item.get("startDate") or {}).get("year"),
                season=item.get("season"), format=item.get("format"), status=status,
                episodes=total, aired=aired, nextEpisode=next_episode, nextAt=upcoming.get("airingAt"),
                score=item.get("averageScore"), synopsis=plain(item.get("description"), 540),
                genres=[plain(g, 40) for g in (item.get("genres") or [])[:8]],
                providers=[dict(name=k, count=v) for k, v in list(counts.items())[:8]])


RANKING_KINDS = ("anime", "movie", "series")
RANKING_SIZE = 12
ANIME_FIELDS = """
    id isAdult title { english romaji native } synonyms seasonYear startDate { year }
    status format season episodes genres averageScore description(asHtml: false)
    nextAiringEpisode { episode airingAt } coverImage { large }
"""


def _anime_rows(query=None):
    if query is None:
        document = "query { Page(perPage: 16) { media(type: ANIME, sort: TRENDING_DESC) {" + ANIME_FIELDS + " } } }"
        variables = {}
    else:
        document = """query ($q: String!) { Page(perPage: 10) {
          media(search: $q, type: ANIME) { streamingEpisodes { site }
        """ + ANIME_FIELDS + " } } }"
        variables = {"q": query}
    body = json.dumps({"query": document, "variables": variables}).encode()
    with request("https://graphql.anilist.co/", body=body) as response:
        require(response.status == 200)
        results = json.loads(response.read(512 * 1024))["data"]["Page"]["media"]
        require(isinstance(results, list))
    limit = 16 if query is None else 10
    rows = [row for item in results[:limit] if isinstance(item, dict) and (row := anime_row(item))]
    return rows


def anime(query):
    require(isinstance(query, str) and 2 <= len(query.strip()) <= 120 and label(query) == query)
    rows = _anime_rows(query.strip())
    # Keep direct title matches first, followed by the series before spinoffs.
    term = query.strip().casefold()
    return sorted(rows, key=lambda r: (term != r["title"].casefold(), r["format"] not in ("TV", "TV_SHORT")))


SCREEN_ID = re.compile(r"tt[0-9]{7,10}")


def screen_cover(ident):
    require(isinstance(ident, str) and SCREEN_ID.fullmatch(ident))
    return _picture("https://images.metahub.space/poster/medium/" + ident + "/img")


def _screen_matches(kind, query=None):
    # Only title metadata. Ignore all supplied links, including artwork and playback URLs.
    require(kind in ("movie", "series"))
    if query is None:
        # The normal top endpoint redirects. Pin its final origin just like the poster reader.
        url = "https://cinemeta-catalogs.strem.io/top/catalog/" + kind + "/top.json"
    else:
        url = "https://v3-cinemeta.strem.io/catalog/" + kind + "/top/search=" + quote(query, safe="") + ".json"
    try:
        with request(url, timeout=5) as response:
            require(response.status == 200 and response.headers.get_content_type() == "application/json")
            matches = json.loads(response.read(2 * 1024 * 1024))["metas"]
            require(isinstance(matches, list))
    except (OSError, ValueError, KeyError, TypeError, Hold, http.client.HTTPException):
        return None
    rows = []
    terms = re.findall(r"\w+", (query or "").casefold())
    for item in matches[:24]:
        if not isinstance(item, dict) or item.get("type") != kind:
            continue
        ident = item.get("id")
        title = plain(item.get("name"))
        if not title or not isinstance(ident, str) or not SCREEN_ID.fullmatch(ident):
            continue
        year = re.match(r"\d{4}", str(item.get("releaseInfo")))
        year = int(year[0]) if year else None
        # Avoid unrelated fuzzy suggestions for a multi-word title.
        if any(t not in title.casefold() and t != str(year) for t in terms):
            continue
        genres = item.get("genres")
        genres = [plain(g, 40) for g in genres[:8]] if isinstance(genres, list) else []
        adult = bool(item.get("isAdult") or item.get("adult") or any(g.casefold() == "adult" for g in genres))
        rating = str(item.get("imdbRating", ""))
        score = round(float(rating) * 10) if re.fullmatch(r"(?:[0-9](?:\.[0-9])?|10(?:\.0)?)", rating) else None
        rows.append(dict(id=ident, title=title, adult=adult, aliases=[], poster="/screen-cover/" + key(ident),
                         format=kind.upper(), year=year, status=None, season=None, score=score,
                         episodes=None, aired=None, nextEpisode=None, nextAt=None, providers=[],
                         genres=genres, synopsis=plain(item.get("description"), 540)))
        if query is not None and len(rows) == 6:
            break
    return rows


def trending(kind):
    require(kind in RANKING_KINDS)
    rows = _anime_rows() if kind == "anime" else _screen_matches(kind)
    # Preserve source order and keep the first entry for each title ID.
    ranked = {}
    for row in rows or []:
        if row["poster"]:
            ranked.setdefault(row["id"], row)
        if len(ranked) == RANKING_SIZE:
            break
    require(ranked)
    return list(ranked.values())


def screen(query):
    require(isinstance(query, str) and 2 <= len(query.strip()) <= 120 and label(query) == query)
    query = query.strip()
    with ThreadPoolExecutor(max_workers=2) as pool:
        groups = list(pool.map(lambda kind: _screen_matches(kind, query), ("movie", "series")))
    require(any(group is not None for group in groups))
    # Preserve the source rankings for same-name films and series.
    pairs = zip_longest(groups[0] or [], groups[1] or [])
    rows = [row for pair in pairs for row in pair if row]
    term = query.casefold()
    rows.sort(key=lambda r: (r["title"].casefold() != term, not r["title"].casefold().startswith(term)))
    return rows[:6]


def seasons(ident):
    require(isinstance(ident, str) and SCREEN_ID.fullmatch(ident))
    with request("https://v3-cinemeta.strem.io/meta/series/" + ident + ".json") as response:
        require(response.status == 200 and response.headers.get_content_type() == "application/json")
        meta = json.loads(response.read(8 * 1024 * 1024))["meta"]
    require(meta.get("id") == ident and meta.get("type") == "series" and isinstance(meta.get("videos"), list))
    now = datetime.now(timezone.utc)
    released = {}
    for video in meta["videos"]:
        if not isinstance(video, dict):
            continue
        season, episode, stamp = video.get("season"), video.get("episode"), video.get("released")
        if type(season) is not int or type(episode) is not int or min(season, episode) <= 0:
            continue
        if not isinstance(stamp, str):
            continue
        try:
            airdate = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
        except ValueError:
            continue
        if airdate.tzinfo is not None and airdate <= now:
            released.setdefault(season, set()).add(episode)
    rows = [dict(season=s, episodes=sorted(released[s])) for s in sorted(released)]
    require(len(json.dumps(rows)) < 64000)
    return rows


GUIDE_LIMIT = 8 * 1024**2
TITLE_ART = re.compile(
    r"https://(?:s4\.anilist\.co/file/anilistcdn/(?:media/anime/banner|staff/medium)/"
    r"[A-Za-z0-9_-]{1,100}\.(?:jpg|jpeg|png|webp)"
    r"|images\.metahub\.space/background/medium/tt[0-9]{7,10}/img"
    r"|static\.tvmaze\.com/uploads/images/medium_portrait/[0-9]{1,7}/[0-9]{1,10}\.(?:jpg|jpeg|png|webp))"
)


def anime_id(value):
    if isinstance(value, str) and re.fullmatch(r"[1-9][0-9]{0,8}", value):
        value = int(value)
    require(type(value) is int and 0 < value < 10**9, "Invalid AniList ID.")
    return value


def _metadata_bytes(response, limit):
    require(response.status == 200 and response.headers.get_content_type() == "application/json")
    require(response.getheader("Content-Encoding", "identity") == "identity")
    if response.length is not None:
        require(0 < response.length <= limit)
    data = response.read(limit + 1)
    require(0 < len(data) <= limit)
    return data


def guide(ident):
    # Long-running series can exceed the normal feed cap. Only this exact
    # endpoint gets the larger budget. Never follow redirects or supplied links.
    with request(f"https://api.ani.zip/mappings?anilist_id={anime_id(ident)}") as response:
        return _metadata_bytes(response, GUIDE_LIMIT)


def _name(value, limit=100):
    text = plain(value, limit)
    return "" if re.search(r"[<>\\\x00-\x1f]|://|[?&]\w+=", text) else text


def _list(value):
    return value if isinstance(value, list) else []


def _field(obj, *path):
    for key in path:
        if not isinstance(obj, dict):
            return None
        obj = obj.get(key)
    return obj


def _art(value):
    return value if isinstance(value, str) and TITLE_ART.fullmatch(value) else ""


def title_art(address):
    require(_art(address))
    return _picture(address)


TITLE_QUERY = """query Title($id: Int!) {
  Media(id: $id, type: ANIME) {
    id isAdult description(asHtml: false) duration countryOfOrigin bannerImage
    studios(isMain: true) { nodes { name } }
    staff(sort: [RELEVANCE], perPage: 12) { edges { role node { name { full } } } }
    characters(sort: [ROLE, RELEVANCE], perPage: 12) {
      edges { node { name { full } } voiceActors(language: JAPANESE) { name { full } image { medium } } }
    }
  }
}"""


def _anime_info(ident):
    document = TITLE_QUERY
    body = json.dumps({"query": document, "variables": {"id": ident}}).encode()
    with request("https://graphql.anilist.co/", body=body) as response:
        row = json.loads(_metadata_bytes(response, 512 * 1024))["data"]["Media"]
    require(isinstance(row, dict) and type(row.get("id")) is int and row["id"] == ident
            and type(row.get("isAdult")) is bool)
    cast, directors, studios = [], [], []
    for edge in _list(_field(row, "characters", "edges"))[:12]:
        role = _name(_field(edge, "node", "name", "full"))
        for actor in _list(_field(edge, "voiceActors"))[:1]:
            name = _name(_field(actor, "name", "full"))
            if name and role:
                photo = _art(_field(actor, "image", "medium"))
                cast.append(dict(name=name, role=role, photo=photo))
    for edge in _list(_field(row, "staff", "edges"))[:12]:
        if re.match(r"^(?:Series )?Director(?:$| \()", _name(_field(edge, "role"))):
            name = _name(_field(edge, "node", "name", "full"))
            if name and name not in directors:
                directors.append(name)
    for node in _list(_field(row, "studios", "nodes"))[:5]:
        if name := _name(_field(node, "name")):
            studios.append(name)
    minutes = row.get("duration")
    runtime = f"{minutes} min" if type(minutes) is int and 0 < minutes < 1440 else ""
    return dict(cast=cast, castCredit="AniList", directors=directors, studios=studios,
                backdrop=_art(row.get("bannerImage")), synopsis=_name(row.get("description"), 1800),
                runtime=runtime, country=_name(row.get("countryOfOrigin"), 40), rating="")


def _tv_cast(ident):
    # TVmaze's documented IMDb lookup returns 301. Extract the numeric match
    # but build our own fixed-origin cast request. No redirect is followed.
    with request("https://api.tvmaze.com/lookup/shows?imdb=" + ident, timeout=3) as response:
        require(response.status == 301)
        match = re.fullmatch(r"https://api\.tvmaze\.com/shows/([1-9][0-9]{0,8})",
                             response.getheader("Location", ""))
        require(match)
    with request(f"https://api.tvmaze.com/shows/{match[1]}/cast", timeout=3) as response:
        rows = json.loads(_metadata_bytes(response, 1024 * 1024))
    cast = []
    for row in _list(rows)[:12]:
        person = _field(row, "person")
        name = _name(_field(person, "name"))
        if name:
            cast.append(dict(name=name, role=_name(_field(row, "character", "name")),
                             photo=_art(_field(person, "image", "medium"))))
    return cast


def _screen_info(ident, kind):
    require(kind in ("series", "movie") and isinstance(ident, str) and SCREEN_ID.fullmatch(ident))
    with request(f"https://v3-cinemeta.strem.io/meta/{kind}/{ident}.json") as response:
        row = json.loads(_metadata_bytes(response, 8 * 1024 * 1024))["meta"]
    require(isinstance(row, dict) and row.get("id") == ident and row.get("type") == kind)
    cast, credit = [], "Cinemeta"
    if kind == "series":
        try:
            cast = _tv_cast(ident)
        except (Hold, OSError, ValueError, TypeError, http.client.HTTPException):
            pass  # Cinemeta still supplies names if the optional photo lookup fails.
    if cast:
        credit = "TVmaze"
    else:
        cast = [dict(name=name, role="", photo="") for value in _list(row.get("cast"))[:12]
                if (name := _name(value))]
    directors = [name for value in _list(row.get("director"))[:5] if (name := _name(value))]
    return dict(cast=cast, castCredit=credit, directors=directors, studios=[],
                tmdb=int(row["moviedb_id"]) if re.fullmatch(r"[1-9][0-9]{0,9}", str(row.get("moviedb_id"))) else None,
                backdrop=f"https://images.metahub.space/background/medium/{ident}/img",
                synopsis=_name(row.get("description"), 1800), runtime=_name(row.get("runtime"), 40),
                country=_name(row.get("country")), rating=_name(row.get("certification"), 20))


def title_info(ident, kind):
    if kind == "anime":
        return _anime_info(anime_id(ident))
    return _screen_info(ident, kind)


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
        if op == "trending":
            return send(sock, {"rows": trending(payload["kind"])})
        if op == "screen":
            return send(sock, {"rows": screen(payload["query"])})
        if op == "seasons":
            return send(sock, {"rows": seasons(payload["ident"])})
        if op == "guide":
            data = guide(payload["ident"])
            send(sock, {"size": len(data)})
            sent = True
            sock.sendall(data)
            return
        if op == "title_info":
            return send(sock, {"info": title_info(payload["ident"], payload["kind"])})
        if op in ("cover", "screen_cover", "title_art"):
            if op == "title_art":
                data, mime = title_art(payload["address"])
            elif op == "cover":
                data, mime = cover(payload["filename"])
            else:
                data, mime = screen_cover(payload["ident"])
            send(sock, {"size": len(data), "mime": mime})
            sent = True
            sock.sendall(data)
            return
        require(op in ("feed", "video", "segment"))
        span = payload.get("span") if op == "video" else None
        require(span is None or RANGE.fullmatch(span))
        with request(payload["url"], span) as response:
            if op == "segment":
                require(response.status == 200 and response.getheader("Content-Encoding", "identity") == "identity")
                require(response.headers.get_content_type() not in ("text/html", "application/json"))
                limit = 32 * 1024**2
                if response.length is not None:
                    require(0 < response.length <= limit)
                data = response.read(limit + 1)
                require(0 < len(data) <= limit)
                send(sock, {"size": len(data)})
                sent = True
                sock.sendall(data)
                return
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
