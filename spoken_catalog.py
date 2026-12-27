"""Public HTML catalog adapters. Never return provider URLs to the player."""
from html import unescape
import json
import os
from pathlib import Path
import re
from urllib.parse import quote_plus

from services import key, require
import stream_client

def load_catalogs(path):
    if not path.exists():
        return {}, {}
    sites, media = {}, {}
    host = re.compile(r"(?:[a-z0-9][a-z0-9-]{0,62}\.)+[a-z]{2,63}")
    config = json.loads(path.read_text())
    if not isinstance(config, dict) or len(config) > 6:
        raise ValueError("Expected up to six private book catalogs")
    for name, row in config.items():
        if (not re.fullmatch("[a-z][a-z0-9_-]{1,30}", name)
                or name in {"all", "archive", "librivox", "constructor", "prototype"}
                or not isinstance(row, dict) or not host.fullmatch(str(row.get("host")))
                or not isinstance(row.get("media"), list) or not 1 <= len(row["media"]) <= 8
                or not all(isinstance(h, str) and host.fullmatch(h) for h in row["media"])):
            raise ValueError("Invalid private book catalog")
        sites[name], media[name] = row["host"], row["media"]
    return sites, media


SITES, MEDIA = load_catalogs(Path(os.getenv("DATA_DIR", "./state")) / "book-catalogs.json")
SLUG = r"[a-z0-9-]{2,140}"


def page(url):
    return stream_client.read_feed(url, 1048576).decode(errors="replace")


def entry(ident, label):
    name = unescape(re.sub("<[^>]+>", "", label)).strip()
    name = re.sub(r"(?i)\s+audio\s*book.*$", "", name)
    parts = re.split(r"\s+[–—-]\s+", name, maxsplit=1)
    return dict(id=ident, title=parts[-1][:180], author=parts[0][:160] if len(parts)>1 else "")


def search(query, index):
    host = SITES[index]
    series = query == "acotar"
    query = "court" if series else query
    html = page("https://" + host + "/?s=" + quote_plus(query))
    pattern = r'<h2 class="(?:entry-title|title-post)">\s*<a href="https://' + re.escape(host) + '/(' + SLUG + r')/"[^>]*>(.*?)</a>'
    rows = [entry(index + ":" + slug, label) for slug, label in re.findall(pattern, html, re.S)][:30]
    if series:
        return [row for row in rows if row["title"].startswith("A Court of ") and "Maas" in row["author"]]
    return rows


def details(ident):
    index, slug = ident.split(":", 1)
    require(index in SITES and re.fullmatch(SLUG, slug), "Invalid edition.")
    url = "https://" + SITES[index] + "/" + slug + "/"
    first = page(url)
    heading = re.search(r"<h1[^>]*>(.*?)</h1>", first, re.S)
    require(heading, "Edition unavailable.")
    book = entry(ident, heading[1])
    pages = set(map(int, re.findall('href="' + re.escape(url) + r'(\d{1,3})/"', first)))
    last = max(pages | {1})
    require(last <= 24, "Too many recording pages.")
    links = {}
    for n in range(1, last+1):
        html = first if n == 1 else page(url + str(n) + "/")
        hosts = "|".join(map(re.escape, MEDIA[index]))
        sources = re.findall(r'<source [^>]*src="(https://(?:' + hosts + r')/wp-content/uploads/[^"<>]+?\.mp3(?:\?_=[0-9]+)?)"', html)
        require(sources, "No direct MP3 recording for this edition.")
        for src in sources:
            links[key(src)] = [src]
    book["chapters"] = [dict(id=k, title=f"Part {n}", size=0) for n,k in enumerate(links, 1)]
    return book, links
