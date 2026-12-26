"""Single-household media service. Keep all state under DATA_DIR."""
import functools
import json
import os
import re
import secrets
import sqlite3
import threading
import time
from pathlib import Path

import media
from manifest import manifest, words
from services import Client, Hold, Prowlarr, Qbit, key, label, require


def now():
    return int(time.time())


def public(row):
    return {k: v for k, v in row.items() if k not in
            {"path", "folder", "incoming", "route", "index", "cover", "name", "tag", "episodeKey"}}


class Store:
    def __init__(self, directory):
        directory.mkdir(parents=True, exist_ok=True)
        self.lock = threading.RLock()
        self.db = sqlite3.connect(directory / "reelbell.sqlite", check_same_thread=False)
        self.db.execute("CREATE TABLE IF NOT EXISTS records (bucket, id, value, PRIMARY KEY(bucket,id))")

    def all(self, bucket):
        with self.lock:
            return {i: json.loads(v) for i, v in self.db.execute(
                "SELECT id,value FROM records WHERE bucket=?", (bucket,))}

    def put(self, bucket, ident, value):
        with self.lock, self.db:
            if value is None:
                self.db.execute("DELETE FROM records WHERE bucket=? AND id=?", (bucket, ident))
            else:
                self.db.execute("INSERT OR REPLACE INTO records VALUES(?,?,?)",
                                (bucket, ident, json.dumps(value)))


class Reelbell:
    def __init__(self):
        self.data = Path(os.getenv("DATA_DIR", "./state")).resolve()
        self.root = Path(os.getenv("MEDIA_ROOT", "/media")).resolve()
        self.incoming = Path(os.getenv("INCOMING_ROOT", "/incoming")).resolve()
        self.save = os.getenv("QBIT_SAVE_PATH", "/downloads/downloads/reelbell").rstrip("/")
        self.store = Store(self.data)
        self.prowl = Prowlarr()
        self.q = Qbit()
        self.arr = {name: Client(name) for name in ["RADARR", "SONARR"]}
        self.services = {}
        self.library = {}
        self.offers = {}
        self.tickets = {}
        self.lock = threading.RLock()
        self.wake = threading.Event()
        self.refresh = threading.Event()
        self.token = secrets.token_urlsafe()
        self.scanned = None

    def sync_arr(self, name):
        client = self.arr[name]
        route = "/api/v3/"
        titles = client.call(route + ("movie" if name == "RADARR" else "series"), timeout=45)
        catalog = {}
        for t in titles:
            folder = Path(t.get("path") or "").name
            catalog[folder] = dict(title=label(t["title"]), year=str(t.get("year") or ""),
                                   overview=str(t.get("overview") or "")[:600] if not re.search(
                                       r"https?://|[/\\]|apikey", t.get("overview") or "", re.I) else "",
                                   genres=[label(g) for g in t.get("genres", [])[:4]],
                                   cover=[name, int(t["id"])], monitored=bool(t.get("monitored")),
                                   available=bool(t.get("hasFile") or t.get("statistics", {}).get("episodeFileCount")))
        self.store.put("catalog", name, catalog)
        status = client.call(route + "system/status")
        indexes = client.call(route + "indexer")
        quality = client.call(route + "qualityprofile")
        self.services[name] = dict(state="Connected", version=label(status["version"]),
                                   count=len(titles), profiles=[label(i["name"]) for i in quality],
                                   indexers=[dict(name=label(i["name"]), rss=bool(i.get("enableRss")),
                                                  search=bool(i.get("enableInteractiveSearch"))) for i in indexes])

    def scan(self):
        rows = media.scan(self.root)
        catalogs = self.store.all("catalog")
        for entry in rows.values():
            name = "RADARR" if entry["kind"] == "Movie" else "SONARR"
            match = catalogs.get(name, {}).get(entry["folder"])
            if match:
                entry.update(match)
        for digest, j in self.store.all("jobs").items():
            if j["state"] == "Ready":
                entry = self.staged(j)
                if entry["episode"]:
                    names = {e["title"] for e in rows.values() if e["kind"] == "Series"
                             and words(e["title"]) == words(entry["title"])}
                    if len(names) == 1:
                        entry["title"] = names.pop()
                try:
                    with media.opened(entry):
                        rows[entry["id"]] = entry
                except Exception:
                    self.store.put("jobs", digest, dict(j, state="Held · file changed"))
        self.library = rows
        self.scanned = now()

    def staged(self, j):
        display = j["title"].replace(".", " ").replace("_", " ")
        ep = media.EP.search(display)
        series = display[:ep.start()].strip(" -") if ep else ""
        path = self.incoming / j["tag"] / j["name"]
        return dict(id=key(j["tag"]), path=path, title=series or j["title"],
                    episode=ep[0].upper() if ep else "", kind="Series" if ep else "Movie",
                    year="", mtime=j["created"], incoming=j["incoming"], size=j["size"])

    def verify_one(self, digest, j, rows):
        matches = [r for r in rows if r["hash"] == digest and r["tags"] == j["tag"]]
        if (len(matches) != 1 or matches[0]["progress"] != 1
                or matches[0].get("state") in {"moving", "checkingDL", "checkingUP", "checkingResumeData"}):
            return
        try:
            path = self.incoming / j["tag"] / j["name"]
            j["incoming"] = media.fingerprint(path.lstat())
            media.inspect(self.staged(j), verify=True)
            j["state"] = "Ready"
        except Exception:
            j["state"] = "Held · media verification failed"
        self.store.put("jobs", digest, j)
        self.refresh.set()

    def verify(self):
        while True:
            try:
                jobs = self.store.all("jobs")
                pending = [k for k, v in jobs.items() if v["state"] == "Transferring"]
                if pending:
                    with self.q.lock:
                        self.q.login()
                        rows = self.q.jobs()
                    for digest in pending:
                        self.verify_one(digest, jobs[digest], rows)
            except Exception:
                pass
            time.sleep(30)

    def poll(self, idx, source, prev, disabled_until=0):
        if disabled_until > now():
            if prev.get("pausedUntil") != disabled_until:
                self.store.put("feeds", str(idx), dict(prev, source=source, due=disabled_until,
                                                        pausedUntil=disabled_until))
            return
        if prev.get("pausedUntil"):
            if prev["pausedUntil"] > now():
                return
            prev.pop("pausedUntil")
            prev.update(due=0, failures=0)
        if prev["due"] is None or prev["due"] > now():
            return
        try:
            items = self.prowl.feed(idx, source)
            prev = dict(rows=items, failures=0, last=now(), due=now() + 900)
        except Exception:
            n = prev["failures"] + 1
            prev.update(failures=n, due=now() + 60 * 2**(n-1) if n < 4 else None)
        self.store.put("feeds", str(idx), dict(prev, source=source))

    def feeds(self):
        while True:
            try:
                if self.prowl.base:
                    sources = self.prowl.sources()
                    self.services["PROWLARR"] = dict(state="Connected", count=len(sources))
                    holds = self.prowl.cooldowns()
                    old = self.store.all("feeds")
                    for i in old.keys() - set(map(str, sources)):
                        self.store.put("feeds", i, None)
                    for idx, source in sources.items():
                        prev = old.get(str(idx), dict(rows=[], failures=0, last=None, due=0))
                        self.poll(idx, source, prev, holds.get(idx, 0))
            except Exception:
                self.services["PROWLARR"] = dict(state="Unavailable")
            self.wake.wait(60)
            self.wake.clear()

    def run(self):
        for target in [self.feeds, self.verify, self.sync]:
            threading.Thread(target=target, daemon=True).start()

    def sync(self):
        due = 0
        while True:
            try:
                self.scan()
                if now() >= due:
                    for name, client in self.arr.items():
                        if client.base:
                            try:
                                self.sync_arr(name)
                            except Exception:
                                self.services[name] = dict(state="Unavailable")
                    self.scan()
                    due = now() + 900
            except Exception:
                self.scanned = None
            self.refresh.wait(120)
            self.refresh.clear()

    def remember(self, rows):
        with self.lock:
            self.offers = {i: v for i, v in self.offers.items() if v[0] > now()}
            for r in rows:
                self.offers[r["id"]] = (now() + 1200, r)
            while len(self.offers) > 3000:
                self.offers.pop(next(iter(self.offers)))
        return [dict(public(r), checkable=bool(r["route"] and r["size"] > 0)) for r in rows]

    def home(self):
        feeds = self.store.all("feeds")
        recent = self.remember([r for f in feeds.values() for r in f["rows"]])
        follows = self.store.all("follow")
        for row in recent:
            title = words(row["title"])
            for show in follows.values():
                match = re.match(re.escape(words(show["title"])) + r" s(\d+)e(\d+)\b", title)
                if match and int(match[1]) == show["season"] and int(match[2]) > show["after"]:
                    row["following"] = True
        return dict(token=self.token, scanned=self.scanned, library=[public(e) for e in self.library.values()],
                    history=self.store.all("history"), saved=self.store.all("saved"), follows=follows, recent=recent,
                    feeds={i: {k: v for k, v in f.items() if k != "rows"} for i, f in feeds.items()},
                    services={name: self.services.get(name, dict(state="Connecting" if c.base else "Not configured"))
                              for name, c in {**self.arr, "PROWLARR": self.prowl}.items()},
                    managed=[public(j) for j in self.store.all("jobs").values()])

    def queue(self):
        if not self.q.base:
            return dict(state="Not configured", rows=[])
        with self.q.lock:
            self.q.login()
            return dict(state="Connected", rows=[dict(title=label(j["name"]), state=label(j["state"]),
                        size=int(j["size"]), speed=int(j["dlspeed"]), progress=float(j["progress"]))
                        for j in self.q.jobs()])

    def preflight(self, ident):
        expires, r = self.offers.get(ident, (0, {}))
        require(expires > now(), "Selection expired · search again")
        require(r["route"] and r["index"] in self.prowl.sources(), "Missing complete metadata")
        data = self.prowl.call(r["route"], raw=True, timeout=40)
        digest, name, size = manifest(data, r)
        with self.lock:
            self.tickets = {k: v for k, v in self.tickets.items() if v[0] > now()}
            require(len(self.tickets) < 10, "Too many pending checks")
            ticket = secrets.token_urlsafe()
            self.tickets[ticket] = (now() + 120, r, data, digest, name, size)
        return dict(ticket=ticket, title=r["title"], source=r["source"], size=size,
                    format=name.rsplit(".", 1)[1].upper())

    def confirm(self, ticket):
        with self.lock:
            choice = self.tickets.pop(ticket, None)
        require(choice and choice[0] > now(), "Approval expired · check again")
        _, r, data, digest, name, size = choice
        require(r["index"] in self.prowl.sources(), "Source unavailable")
        with self.q.lock:
            self.q.login()
            self.q.check_version()
            jobs = self.store.all("jobs")
            episode = re.match(r"^(.+ s\d+e\d+)\b", words(r["title"]))
            if episode:
                identity = episode[1]
                require(not any(j.get("episodeKey") == identity for j in jobs.values()),
                        "Episode already submitted · check the queue")
            require(digest not in jobs and all(
                digest not in (j["hash"], j.get("infohash_v1")) for j in self.q.jobs()),
                "Already submitted · check the queue")
            tag = "reelbell-" + secrets.token_hex(16)
            folder = self.save + "/" + tag
            require(self.incoming.is_dir() and not os.path.lexists(self.incoming / tag),
                    "Staging mount unavailable")
            j = dict(title=r["title"], name=name, size=size, tag=tag, created=now(),
                     state="Needs review · check client", episodeKey=identity if episode else "")
            self.store.put("jobs", digest, j)
            try:
                self.q.add(data, tag, folder)
                self.q.start(digest, tag, folder, name, size)
            except Hold:
                raise
            except Exception:
                raise Hold("Submission uncertain · inspect the queue before taking action") from None
            self.store.put("jobs", digest, dict(j, state="Transferring"))
        return dict(ok=True)

    def action(self, route, body):
        ident = str(body.get("id", ""))
        if route == "search":
            query = str(body["query"]).strip()
            require(2 <= len(query) <= 120 and label(query) == query, "Enter a title")
            return self.remember(self.prowl.search(query))
        if route == "check":
            return self.preflight(ident)
        if route == "confirm":
            return self.confirm(body["ticket"])
        if route == "progress":
            require(ident in self.library, "Media unavailable")
            p, d = float(body["position"]), float(body["duration"])
            require(0 <= p <= d <= 604800, "Invalid position")
            self.store.put("history", ident, dict(position=p, duration=d, updated=now(), done=body["done"] is True))
        elif route == "save":
            require(ident in self.library, "Media unavailable")
            self.store.put("saved", ident, now() if body["saved"] is True else None)
        elif route == "follow":
            title = str(body["title"]).strip()
            season, after = int(body["season"]), int(body["after"])
            require(title and label(title) == title and words(title) and 0 <= season <= 999
                    and 0 <= after <= 9999, "Check title, season and episode")
            self.store.put("follow", key((words(title), season)), dict(title=title, season=season, after=after))
        elif route == "unfollow":
            self.store.put("follow", ident, None)
        elif route == "retry":
            feed = self.store.all("feeds")[ident]
            require(feed.get("pausedUntil", 0) <= now(), "Waiting for Prowlarr to resume this source")
            self.store.put("feeds", ident, dict(feed, due=0, failures=0))
            self.wake.set()
        elif route == "scan":
            self.refresh.set()
        else:
            raise Hold("Unknown action")
        return dict(ok=True)

    @functools.lru_cache(maxsize=500)
    def probe(self, ident, mtime, size):
        return media.inspect(self.library[ident])

    def picture(self, entry, wide):
        variant = "fanart" if wide else "poster"
        cover = entry.get("cover")
        cache = self.data / (key((cover or entry["id"], variant)) + ".jpg")
        if "incoming" in entry:
            with media.opened(entry):
                pass
        if cache.is_file():
            return cache.read_bytes()
        with media.ART:
            if cache.is_file():
                return cache.read_bytes()
            if "incoming" not in entry and entry["path"].parent.name == entry["folder"]:
                local = entry["path"].with_name(variant + ".jpg")
                if local.is_file() and local.resolve() == local and local.stat().st_size <= 12 * 1024**2:
                    image = local.read_bytes()
                    if image.startswith(b"\xff\xd8"):
                        return image
            if cover:
                try:
                    path = f"/api/v3/mediacover/{cover[1]}/{variant}.jpg"
                    image = self.arr[cover[0]].call(path, raw=True, timeout=5)
                    require(image.startswith((b"\xff\xd8", b"\x89PNG", b"RIFF")))
                except Exception:
                    return media.still(entry, wide)
            else:
                image = media.still(entry, wide)
            tmp = cache.with_suffix("." + secrets.token_hex(8))
            tmp.write_bytes(image)
            tmp.replace(cache)
            return image
