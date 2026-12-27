"""Spoken-word directories. All metadata and media go through the VPN reader."""
import io
import json
import re
import threading
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
from urllib.parse import quote

from services import Hold, key, require
from manifest import words
import stream_client
import spoken_catalog

INDEXES = {"librivox": "librivoxaudio", "archive": "audio_bookspoetry"}
IDENT = re.compile(r"[a-zA-Z0-9_-][a-zA-Z0-9_.-]{0,149}")
LIMIT = 32 * 1024**2
catalog_pool = ThreadPoolExecutor(max_workers=4)
slots = threading.BoundedSemaphore(3)


def catalog_names():
    return list(spoken_catalog.SITES)


def read(path):
    return json.loads(stream_client.read_feed("https://archive.org/" + path, 1048576))


def text(value):
    if isinstance(value, list):
        value = ", ".join(x for x in value if isinstance(x, str))
    return " ".join(value.split())[:180] if isinstance(value, str) else ""


def card(row):
    title, author = text(row.get("title")), text(row.get("creator"))
    if author and title.casefold().endswith(", by " + author.casefold()):
        title = title[:-len(author)-5]
    return dict(id=row["identifier"], title=title, author=author)


def search(query, index):
    require(2 <= len(query) <= 120 and words(query), "Enter a title or author.")
    if index == "all":
        catalogs = [*spoken_catalog.SITES, *INDEXES]
        jobs = [catalog_pool.submit(search, query, name) for name in catalogs]
        rows = {}
        completed = 0
        for name, job in zip(catalogs, jobs):
            try:
                results = job.result()
            except (Hold, KeyError, ValueError, TypeError, OSError):
                continue
            completed += 1
            for row in results:
                rows.setdefault(row["id"], dict(row, catalog=name))
        require(completed, "No catalogs responded. Check the VPN and retry.")
        return list(rows.values())
    if index in spoken_catalog.SITES:
        return spoken_catalog.search(words(query), index)
    require(index in INDEXES, "Unknown catalog.")
    q = "mediatype:audio AND collection:" + INDEXES[index] + " AND format:*MP3* AND (" + words(query) + ")"
    data = read("advancedsearch.php?q=" + quote(q) + "&fl[]=identifier&fl[]=title&fl[]=creator&rows=30&sort[]=downloads+desc&output=json")
    return [card(row) for row in data["response"]["docs"] if IDENT.fullmatch(row["identifier"]) and row.get("title")]


@lru_cache(maxsize=64)
def details(ident):
    if ":" in ident:
        return spoken_catalog.details(ident)
    require(IDENT.fullmatch(ident), "Invalid book ID.")
    data = read("metadata/" + ident)
    meta = data["metadata"]
    groups = meta.get("collection", [])
    if isinstance(groups, str):
        groups = [groups]
    require(meta["identifier"] == ident and meta.get("mediatype") == "audio" and
            set(groups).intersection(INDEXES.values()), "Choose a spoken-word recording.")
    folder = data["dir"]
    require(re.fullmatch(r"/\d+/items/" + re.escape(ident), folder))
    hosts = [data[k] for k in ("d1", "d2") if re.fullmatch(r"(?:ia|dn)\d+[.][a-z0-9-]+[.]archive[.]org", data.get(k, ""))]
    require(hosts, "Recording storage unavailable.")
    files = {}
    for f in data["files"]:
        name = f.get("name", "")
        if not name.lower().endswith(".mp3") or f.get("private") or any(p in ("", ".", "..") for p in name.split("/")):
            continue
        if not str(f.get("size")).isdigit():
            continue
        stem = re.sub(r"(?i)(?:_\d+kb)?\.mp3$", "", name)
        if stem not in files or int(f["size"]) < int(files[stem]["size"]):
            files[stem] = f
    require(0 < len(files) <= 1000, "No supported MP3 chapters found.")
    chapters, links = [], {}
    def order(item):
        stem, f = item
        track = str(f.get("track", "")).split("/")[0]
        return (int(track) if track.isdigit() else 99999, re.sub(r"\d+", lambda m:m[0].zfill(8), stem))
    for stem, f in sorted(files.items(), key=order):
        name = f["name"]
        token = key((ident, name))
        label = text(f.get("title") or stem).replace("_", " ")
        number = re.fullmatch(r".+? ch(?:apter)?[ .-]*(\d+)", label, re.I)
        if number:
            label = "Chapter " + str(int(number[1]))
        chapters.append(dict(id=token, title=label, size=int(f["size"])))
        links[token] = ["https://" + h + folder + "/" + quote(name) for h in hosts]
    return dict(**card(meta), chapters=chapters), links


@lru_cache(maxsize=4)
def audio(ident, token):
    book, links = details(ident)
    require(token in links, "Unknown chapter.")
    size = next(c["size"] for c in book["chapters"] if c["id"] == token)
    require(0 <= size <= LIMIT, "This chapter exceeds the VPN reader’s 32 MB limit.")
    for link in links[token]:
        try:
            with stream_client.channel("segment", url=link) as (meta, source):
                require(0 < meta["size"] <= LIMIT and size in (0, meta["size"]))
                size = meta["size"]
                data = source.read(size)
                require(len(data) == size and (data.startswith(b"ID3") or data[0] == 255 and data[1] >= 224))
                return data
        except (Hold, OSError):
            continue
    raise Hold("Chapter unavailable. Check the VPN or try another edition.")


@lru_cache(maxsize=64)
def jacket(title, author):
    # Match the work and author, avoiding unrelated adaptations.
    term = words(title.split(", by ")[0])
    data = stream_client.read_feed("https://itunes.apple.com/search?entity=audiobook&limit=12&term=" +
                                   quote(term + " " + words(author)), 524288)
    for row in json.loads(data)["results"]:
        label = words(row["collectionName"])
        if not label.startswith(term) or "dramatized" in label:
            continue
        if author and words(author) not in words(row["artistName"]):
            continue
        url = row.get("artworkUrl100", "")
        if not re.fullmatch(r"https://is[0-9]+-ssl[.]mzstatic[.]com/image/thumb/[^?#]+/100x100bb[.]jpg", url):
            continue
        data = stream_client.read_feed(url.replace("100x100bb", "600x600bb"), 1048576)
        if data.startswith(b"\xff\xd8"):
            return data
    raise Hold("No matching cover.")


def serve(handler, app, path, params):
    def arg(k, fallback=""):
        return params.get(k, [fallback])[0]
    try:
        if path == "/api/books":
            if arg("cover"):
                row = app.store.all("books").get(arg("cover"))
                require(row, "Unknown book.")
                with slots:
                    return handler.send(jacket(row["title"], row["author"]), "image/jpeg")
            if arg("id"):
                return handler.send(details(arg("id"))[0])
            if arg("q"):
                return handler.send(search(arg("q"), arg("index", "librivox")))
            saved = list(app.store.all("books").values())
            for book in saved:
                book["downloaded"] = all((app.data / "book-files" / c["id"]).is_file() for c in book["chapters"])
            return handler.send(dict(saved=saved, token=app.token, catalogs=catalog_names()))
        match = re.fullmatch(r"/listen/([^/]+)/([a-f0-9]{32})\.mp3", path)
        require(match and slots.acquire(timeout=3), "Audio busy or unknown chapter.")
        try:
            ident, token = match.groups()
            local = app.data / "book-files" / token
            if local.is_file() and any(c["id"] == token for c in app.store.all("books").get(ident, {}).get("chapters", [])):
                with local.open("rb") as source:
                    return handler.direct(source, local.stat().st_size, mime="audio/mpeg")
            data = audio(ident, token)
            return handler.direct(io.BytesIO(data), len(data), mime="audio/mpeg")
        finally:
            slots.release()
    except (KeyError, TypeError, ValueError, OSError, IndexError):
        raise Hold("Audiobook provider unavailable.") from None
