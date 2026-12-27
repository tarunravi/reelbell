"""On-demand Archive metadata search. Only verified storage paths ever enter the relay."""
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
import json
import re
import threading
import time
from urllib.parse import quote

from manifest import words
from services import Hold, key
from stream_languages import ALIASES

IDENT = re.compile(r"[a-zA-Z0-9_-][a-zA-Z0-9_.-]{0,99}")
EP = re.compile(r"\b(?:s(?:eason )?(\d{1,3}) ?e(?:p(?:isode)? )?(\d{1,4})|(\d{1,3})x(\d{1,4}))\b")
EXTRA = re.compile(r"\b(?:trailers?|teaser|sample|bonus|commentary|reaction|review|behind the scenes|deleted scenes|extras|clip|featurette)\b")
POOL = ThreadPoolExecutor(4, thread_name_prefix="archive-metadata")


def matches(name, titles, year, series):
    text = words(name)
    for title in titles:
        if text != title and not text.startswith(title + " "):
            continue
        rest = text[len(title):].strip()
        if series:
            rest = re.sub(r"^(?:the )?(?:complete series|all \d+ seasons|season \d+)\b", "", rest).strip()
            if re.fullmatch(r"(?:19|20)\d\d (?:19|20)\d\d", rest):
                rest = rest[:4]
        rest = re.sub(r"\b(?:full movie|full hd|hd|blu ray|dvd|\d{3,4}p|remastered)\b", "", rest).strip()
        if not rest or rest == year:
            return True
    return False


def videos(data, ident, titles, year, pair, lang):
    meta = data["metadata"]
    if not matches(meta["title"], titles, year, pair) or ALIASES.get(meta["language"].lower()) != lang:
        return
    date = str(meta.get("date") or meta.get("year") or "")[:4]
    if year and date != year and (not pair or date):
        return
    host, folder = data["d1"], data["dir"]
    if not re.fullmatch(r"(?:ia|dn)\d+[.][a-z0-9-]+[.]archive[.]org", host) or not re.fullmatch(
            r"/\d+/items/" + re.escape(ident), folder):
        return
    for file in data["files"]:
        path = file["name"]
        if (not path.lower().endswith(".mp4") or any(p in ("", ".", "..") for p in path.split("/"))
                or file.get("private") or not re.fullmatch(r"\d{3,4}", str(file.get("height")))):
            continue
        text = words(path)
        if EXTRA.search(text) or not re.fullmatch(r"\d+(?:[.]\d+)?", str(file.get("length"))):
            continue
        codes = list(EP.finditer(text))
        if pair:
            if len(codes) != 1:
                continue
            code = codes[0]
            if (int(code[1] or code[3]), int(code[2] or code[4])) != pair:
                continue
            if re.match(r" (?:e\d+|\d{1,3} mp4|and \d+)\b", text[code.end():]):
                continue
        elif codes or float(file["length"]) < 300:
            continue
        yield int(file["height"]), "https://" + host + folder + "/" + quote(path)


class ArchiveSearch:
    def __init__(self, read):
        self.read = read
        self.lock = threading.Lock()
        self.links = {}
        self.cached = lru_cache(maxsize=24)(self._read)

    def _read(self, url, bucket):
        return json.loads(self.read(url, 1024 * 1024))

    def resolve(self, ident):
        with self.lock:
            return self.links.get(ident)

    def find(self, body, prefs, existing):
        lang = prefs["dub"]
        if lang == "off":
            return [], "Audio matching disabled"
        pair = (int(body["season"]), int(body["episode"])) if "episode" in body else None
        year = str(body.get("year") or "")
        if not pair and not year:
            return [], "Missing film year"
        titles = list(dict.fromkeys(words(t) for t in [body["title"], *body.get("aliases", [])] if words(t)))[:3]
        query = 'mediatype:movies AND format:"MPEG4" AND (' + ' OR '.join(
            'title:"' + title + '"' for title in titles) + ')'
        if not pair:
            query += " AND year:" + year
        url = ("https://archive.org/advancedsearch.php?q=" + quote(query) +
               "&fl[]=identifier&fl[]=title&fl[]=language&rows=40&sort[]=downloads+desc&output=json")
        bucket = int(time.monotonic() // 600)
        def fetch(url):
            return self._read(url, bucket) if body.get("refresh") else self.cached(url, bucket)
        try:
            docs = fetch(url)["response"]["docs"]
            ids = [r["identifier"] for r in docs if isinstance(r.get("title"), str)
                   and isinstance(r.get("language"), str) and ALIASES.get(r["language"].lower()) == lang
                   and matches(r["title"], titles, year, pair) and IDENT.fullmatch(r.get("identifier", ""))][:4]
        except (Hold, OSError, ValueError, KeyError, TypeError, AttributeError):
            return [], "Archive search unavailable"
        def lookup(ident):
            try:
                return list(videos(fetch("https://archive.org/metadata/" + ident), ident, titles, year, pair, lang))
            except (Hold, OSError, ValueError, KeyError, TypeError, AttributeError):
                return None
        groups = list(POOL.map(lookup, ids))
        rows = []
        used = set(existing)
        for height, address in sorted((v for group in groups if group for v in group), reverse=True):
            if address in used:
                continue
            used.add(address)
            ident = key(("archive", address))
            with self.lock:
                self.links[ident] = address
                if len(self.links) > 512:
                    self.links.pop(next(iter(self.links)))
            rows.append(dict(id=ident, title=body["title"], kind="Stream", source="Internet Archive",
                             episode="S%02dE%02d" % pair if pair else "", year=year, quality=f"{height}p",
                             language="Dub" if lang == "en" else "Dub · " + lang.upper()))
            if len(rows) == 4:
                break
        if groups and all(g is None for g in groups):
            return [], "Archive metadata unavailable"
        return rows, "" if rows else "No additional exact match"
