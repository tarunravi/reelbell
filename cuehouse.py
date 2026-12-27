"""Single-household media service. Keep all state under DATA_DIR."""
from concurrent.futures import ThreadPoolExecutor
from itertools import zip_longest
import functools
import json
import os
import re
import secrets
import sqlite3
import subprocess
import threading
import time
from pathlib import Path

import media
import core
import connections
from streams import Streams
from stream_client import Directory, read_feed
from manifest import manifest, words
from services import Hold, Qbit, key, label, require
from sources import Sources
from catalogs import ADAPTERS
from requests_db import Requests, rank, integer
from picks import find_releases
from stream_choices import StreamChoices
import episode_guide
import audiobooks
import subtitles
import stream_languages


def now():
    return int(time.time())


def public(row):
    return {k: v for k, v in row.items() if k not in
            {"path", "folder", "incoming", "route", "index", "cover", "name", "tag", "episodeKey", "art", "request"}}


class Store:
    def __init__(self, directory):
        directory.mkdir(parents=True, exist_ok=True)
        self.lock = threading.RLock()
        database = directory / "cuehouse.sqlite"
        legacy = directory / "reelbell.sqlite"
        self.db = sqlite3.connect(legacy if legacy.is_file() and not database.exists() else database,
                                  check_same_thread=False)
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


class Cuehouse:
    def __init__(self):
        self.data = Path(os.getenv("DATA_DIR", "./state")).resolve()
        self.root = Path(os.getenv("MEDIA_ROOT", "/media")).resolve()
        self.incoming = Path(os.getenv("INCOMING_ROOT", "/incoming")).resolve()
        self.save = os.getenv("QBIT_SAVE_PATH", "/downloads/downloads/reelbell").rstrip("/")
        self.store = Store(self.data)
        self.sources = Sources(self.store, adapters=ADAPTERS)
        self.streams = Streams(self.store, read_feed)
        self.directory = Directory(self.store)
        self.streams.indexes.catalog = self.directory.anime_catalog
        self.stream_choices = StreamChoices(self.streams)
        self.q = Qbit()
        self.library = {}
        self.offers = {}
        self.search_cache = {}
        self.tickets = {}
        self.lock = threading.RLock()
        self.wake = threading.Event()
        self.refresh = threading.Event()
        self.token = secrets.token_urlsafe()
        self.scanned = None

        self.pool = ThreadPoolExecutor(max_workers=6)
        self.requests = Requests(self)
        self.source_lock = threading.RLock()

    def scan(self):
        rows = media.scan(self.root)
        # Optional local snapshots preserve artwork and descriptions after a migration.
        details = self.store.all("details")
        for entry in rows.values():
            match = details.get(key((entry["kind"], entry["folder"])), {})
            entry.update({k: match[k] for k in ("title", "year", "overview", "genres", "art") if k in match})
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
        if j.get("movieTitle"):
            return dict(id=key(j["tag"]), path=self.incoming / j["tag"] / j["name"],
                        title=j["movieTitle"], year=j.get("movieYear", ""), kind="Movie", episode="",
                        mtime=j["created"], incoming=j["incoming"], size=j["size"], downloaded=True)
        if j.get("displayEpisode"):
            display = j["displayTitle"] + " " + j["displayEpisode"]
        ep = media.EP.search(display)
        series = display[:ep.start()].strip(" -") if ep else ""
        path = self.incoming / j["tag"] / j["name"]
        return dict(id=key(j["tag"]), path=path, downloaded=True, title=series or j["title"],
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
            j.pop("verificationError", None)
        except Exception as exc:
            j["state"] = "Held · media verification failed"
            if isinstance(exc, Hold):
                j["verificationError"] = str(exc)
            elif isinstance(exc, subprocess.TimeoutExpired):
                j["verificationError"] = "The decoder timed out."
            elif isinstance(exc, subprocess.CalledProcessError):
                j["verificationError"] = "The file could not be decoded completely."
            else:
                j["verificationError"] = "The file is missing, changed or unreadable."
        self.store.put("jobs", digest, j)
        self.requests.reconcile()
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
                        job = jobs[digest]
                        matches = [r for r in rows if r["hash"] == digest and r["tags"] == job["tag"]]
                        if not matches or matches[0].get("state") in ("error", "missingFiles"):
                            job["state"] = "Held · check the missing job or files in qBittorrent"
                            self.store.put("jobs", digest, job)
                            self.requests.reconcile()
                        else:
                            self.verify_one(digest, job, rows)
            except Exception:
                # Lost connectivity is not evidence that an existing job disappeared.
                pass
            time.sleep(30)

    def poll(self, source, prev):
        ident = source["id"]
        if prev.get("due", 0) > now():
            return
        try:
            revision = self.sources.get(ident)["revision"]
        except Hold:
            return
        try:
            items = self.sources.feed(ident)
            current = dict(rows=items, failures=0, last=now(), due=now() + 900, error="")
        except Exception as exc:
            n = prev.get("failures", 0) + 1
            reason = str(exc) if isinstance(exc, Hold) else "Unexpected feed format. Test the source URL."
            current = dict(prev, failures=n, due=now() + 60 * 2**min(6, n - 1), error=reason)
        with self.source_lock:
            active = self.store.all("sources").get(ident)
            if active and active["enabled"] and revision == active["revision"]:
                self.store.put("snapshots", ident, dict(current, source=source["name"]))

    def feeds(self):
        while True:
            self.wake.clear()
            try:
                cache = self.store.all("snapshots")
                jobs = [self.pool.submit(self.poll, src, cache.get(src["id"], dict(rows=[], last=None)))
                        for src in self.sources.list() if src["enabled"]]
                for job in jobs:
                    job.result()
            except Exception:
                pass
            self.wake.wait(30)

    def run(self):
        self.scan()
        for target in [self.feeds, self.verify, self.sync, self.requests.run]:
            threading.Thread(target=target, daemon=True).start()

    def sync(self):
        while True:
            self.refresh.wait(120)
            self.refresh.clear()
            try:
                self.scan()
                self.requests.reconcile()
            except Exception:
                self.scanned = None

    def recent(self):
        active = {s["id"] for s in self.sources.list() if s["enabled"]}
        feeds = [f["rows"] for i, f in self.store.all("snapshots").items() if i in active]
        return [row for batch in zip_longest(*feeds) for row in batch if row]

    def search(self, query):
        require(isinstance(query, str) and 2 <= len(query.strip()) <= 160 and label(query) == query
                and words(query), "Enter a title with 2 to 160 characters.")
        enabled = [s["id"] for s in self.sources.list() if s["enabled"]]
        require(enabled, "No enabled sources. Add a direct feed in Sources.")
        terms = words(query).split()
        results = {r["id"]: r for r in self.recent() if all(t in words(r["title"]) for t in terms)}
        cache = self.store.all("snapshots")
        jobs = []
        good = 0
        for ident in enabled:
            source = self.sources.get(ident)
            cached = cache.get(ident, {})
            static = source["kind"] in ("rss", "atom") and "{query}" not in source["url"]
            if static and cached.get("last"):
                good += 1
            elif static and cached.get("error") and cached.get("due", 0) > now():
                # Static feeds are retried by poll(). Repeating the same failed
                # request for every episode spelling would ignore its backoff.
                continue
            else:
                jobs.append(self.pool.submit(self.sources.search, ident, query.strip()))
        for job in jobs:
            try:
                rows = job.result()
                good += 1
                results.update((r["id"], r) for r in rows if all(t in words(r["title"]) for t in terms))
            except Exception:
                continue
        require(good or results, "No sources responded. Check Sources for errors and retry.")
        return sorted(results.values(), key=rank)[:500]

    def find(self, query):
        require(isinstance(query, str) and 2 <= len(query.strip()) <= 160, "Enter a title.")
        cache_key = query.strip().casefold()
        with self.lock:
            expires, rows = self.search_cache.get(cache_key, (0, []))
            if expires > now():
                return rows
            revision = self.sources.list()
        rows = self.search(query)
        with self.lock:
            if revision == self.sources.list():
                self.search_cache = {k: v for k, v in self.search_cache.items() if v[0] > now()}
                if len(self.search_cache) >= 12:
                    self.search_cache.pop(next(iter(self.search_cache)))
                self.search_cache[cache_key] = (now() + 90, rows)
        return rows

    def find_episode(self, record, alternatives=False):
        title, season, episode = record["title"], record["season"], record["episode"]
        year = record.get("seriesYear") or record.get("year")
        absolute = episode if season == 1 else None
        aliases = []
        ident = record.get("animeId")
        if ident is not None:
            require(type(ident) is int and 1 <= ident <= 2**31 - 1, "Check the anime ID.")
            catalog = self.directory.anime_catalog
            with catalog.lock:
                row = next((r for r in catalog.known_rows() if r.get("id") == ident), None)
            # After a restart, queued requests may predate the catalog cache.
            if not row:
                try:
                    row = next((r for r in catalog.search(title) if r.get("id") == ident), None)
                except Hold:
                    pass
            require(row, "Series details unavailable. Open the title again or retry shortly.")
            year = year or row.get("year")
            base = re.sub(r"(?i)\s+(?:season\s+\d+|\d+(?:st|nd|rd|th) season|s\d+)$", "", row["title"])
            require(words(title) == words(base) and (not year or not row.get("year") or row["year"] == year),
                    "The series changed. Open the title again.")
            aliases = [a for a in row.get("aliases", []) if 2 <= len(a) <= 160 and words(a)]
            try:
                match = episode_guide.guide(ident)["episodes"].get(str(episode))
            except Hold:
                match = None
            if match and season == 1 and match.get("absolute") == episode:
                season, episode = match["season"], match["episode"]
            elif match and match["season"] == season and match["episode"] == episode:
                absolute = match.get("absolute", absolute)
        return find_releases(self.find, title, season=season, episode=episode, absolute=absolute,
                             aliases=aliases, year=year, quality=record.get("quality", "any"), alternatives=alternatives)

    def picks(self, body, submit):
        title = body.get("title")
        require(isinstance(title, str) and 2 <= len(title.strip()) <= 160, "Enter a title.")
        spec = dict(title=title, kind="movie", quality="any")
        if "episode" in body:
            spec.update(kind="episode", season=integer(body.get("season"), 0, 999, "season"),
                        episode=integer(body["episode"], 1, 9999, "episode"))
            if "animeId" in body:
                spec["animeId"] = body["animeId"]
            if body.get("seriesYear") not in (None, ""):
                spec["seriesYear"] = integer(body["seriesYear"], 1900, 2099, "series year")
            choices = self.find_episode(spec)
        else:
            if body.get("year"):
                spec["year"] = integer(body["year"], 1900, 2099, "year")
            choices = find_releases(self.find, title, year=spec.get("year"))
        if submit:
            require(choices, "No exact release. Check the season or choose a source.")
            return self.requests.create(spec, ranked=choices[:12])
        return self.remember(choices[:30])

    def source_action(self, route, ident, body):
        with self.lock:
            self.search_cache.clear()
        if route == "source_test":
            return self.sources.test(ident)
        with self.source_lock:
            if route == "source_add":
                result = self.sources.add(body)
            elif route == "source_edit":
                result = self.sources.edit(ident, body)
            elif route == "source_remove":
                result = self.sources.remove(ident)
            else:
                raise Hold("Unknown source action.")
            if route != "source_add":
                self.store.put("snapshots", ident, None)
            self.wake.set()
            return result

    def remember(self, rows):
        with self.lock:
            self.offers = {i: v for i, v in self.offers.items() if v[0] > now()}
            for r in rows:
                self.offers[r["id"]] = (now() + 1200, r)
            while len(self.offers) > 3000:
                self.offers.pop(next(iter(self.offers)))
        return [dict(public(r), checkable=bool(r["route"])) for r in rows]

    def stream_list(self):
        return dict(sources=self.streams.list(), items=self.streams.items())

    def home(self):
        feeds = self.store.all("snapshots")
        recent = self.remember(self.recent()[:600])
        follows = self.store.all("follow")
        for row in recent:
            title = words(row["title"])
            for show in follows.values():
                match = re.match(re.escape(words(show["title"])) + r" s(\d+)e(\d+)\b", title)
                if match and int(match[1]) == show["season"] and int(match[2]) > show["after"]:
                    row["following"] = True
        return dict(token=self.token, bookCatalogs=audiobooks.catalog_names(), splitChecks=True, languages=stream_languages.preferences(self.store), streams=self.stream_list(), scanned=self.scanned, library=[public(e) for e in self.library.values()],
                    collection=self.store.all("collection"), history=self.store.all("history"), saved=self.store.all("saved"), follows=follows, recent=recent,
                    feeds={i: dict({k: v for k, v in f.items() if k != "rows"}, count=len(f["rows"]))
                           for i, f in feeds.items()},
                    sources=self.sources.list(), requests=self.requests.list(),
                    managed=[public(j) for j in self.store.all("jobs").values()])

    def queue(self):
        if not self.q.base:
            return dict(state="Not configured", rows=[])
        with self.q.lock:
            self.q.login()
            requests = {digest: job.get("request") for digest, job in self.store.all("jobs").items()}
            return dict(state="Connected", rows=[dict(request=requests.get(j.get("hash")), title=label(j["name"]), state=label(j["state"]),
                        size=int(j["size"]), speed=int(j["dlspeed"]), progress=float(j["progress"]))
                        for j in self.q.jobs()])

    def lookup(self, ident):
        expires, row = self.offers.get(ident, (0, None))
        require(expires > now(), "Selection expired. Search again.")
        return row

    def preflight(self, r):
        self.sources.validate(r)
        magnet = r["route"].startswith("magnet:")
        data = self.q.metadata(r["route"]) if magnet else self.sources.fetch(r)
        digest, name, size = manifest(data, r)
        if magnet:
            require(digest == r["route"].split(":")[-1], "The metadata does not match the selected release.")
        with self.lock:
            self.tickets = {k: v for k, v in self.tickets.items() if v[0] > now()}
            require(len(self.tickets) < 10, "Too many pending checks")
            ticket = secrets.token_urlsafe()
            self.tickets[ticket] = (now() + 120, r, data, digest, name, size)
        return dict(ticket=ticket, title=r["title"], source=r["source"], size=size,
                    format=name.rsplit(".", 1)[1].upper())

    def confirm(self, ticket, request_id=None):
        with self.lock:
            choice = self.tickets.pop(ticket, None)
        require(choice and choice[0] > now(), "Approval expired · check again")
        _, r, data, digest, name, size = choice
        self.sources.validate(r)
        with self.q.lock:
            self.q.login()
            self.q.check_version()
            jobs = self.store.all("jobs")
            episode = re.match(r"^(.+ s\d+e\d+)\b", words(r["title"]))
            record = self.requests.rows().get(request_id, {}) if request_id else {}
            identity = episode[1] if episode else ""
            display = ""
            if record.get("kind") == "episode":
                display = f"S{record['season']:02d}E{record['episode']:02d}"
                identity = words(record["title"] + " " + display)
            if identity:
                require(not any(j.get("episodeKey") == identity for j in jobs.values()),
                        "Episode already submitted · check the queue")
            require(digest not in jobs and all(
                digest not in (j["hash"], j.get("infohash_v1")) for j in self.q.jobs()),
                "Already submitted · check the queue")
            tag = "cuehouse-" + secrets.token_hex(16)
            folder = self.save + "/" + tag
            require(self.incoming.is_dir() and not os.path.lexists(self.incoming / tag),
                    "Staging mount unavailable")
            j = dict(title=r["title"], request=request_id, name=name, size=size, tag=tag, created=now(),
                     state="Needs review · check client", episodeKey=identity)
            if record.get("kind") == "movie":
                j.update(movieTitle=record["title"], movieYear=record.get("year", ""))
            if display:
                j.update(displayTitle=record["title"], displayEpisode=display)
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
        if route == "book_save":
            require(type(body.get("saved")) is bool)
            book = audiobooks.details(ident)[0] if body["saved"] else None
            self.store.put("books", ident, book)
            return dict(saved=body["saved"])
        if route in ("connection_status", "connection_test"):
            return connections.action(self, route, body)
        if route in ("tv_status", "tv_code", "tv_revoke"):
            return self.tv.action(route, body)
        if route == "languages":
            return stream_languages.save(self.store, body)
        if route == "stream_add":
            return self.streams.add(body)
        if route == "stream_refresh":
            return self.streams.refresh(ident)
        if route == "stream_remove":
            return self.streams.remove(ident)
        if route == "stream_check":
            return self.directory.status(check=True)
        if route == "stream_anime":
            return self.directory.anime(body.get("query"))
        if route == "seasons":
            return self.directory.seasons(body.get("id"))
        if route == "title_info":
            return self.directory.title_info(body)
        if route == "screen":
            return self.directory.screen(body.get("query"))
        if route == "trending" and "days" in body:
            return self.directory.top_ten(body.get("kind"), body["days"], self.recent()[:600])
        if route == "trending":
            return self.directory.trending(body.get("kind"))
        if route == "subtitles":
            return subtitles.discover(body) if stream_languages.preferences(self.store)["sub"] == "en" else []
        if route == "episode_guide":
            if "season" in body:
                return episode_guide.television(body.get("id"), body.get("season"))
            return episode_guide.guide(body.get("id"))["episodes"]
        if route == "stream_choices":
            return self.stream_choices.find(body, stream_languages.preferences(self.store))
        if route in ("picks", "download"):
            return self.picks(body, route == "download")
        if route == "search":
            return self.remember(self.find(body.get("query")))
        if route.startswith("source_"):
            return self.source_action(route, ident, body)
        if route == "collect":
            require(re.fullmatch(r"(?:tt)?[0-9]{1,16}", ident) and type(body.get("saved")) is bool,
                    "Choose a catalog title.")
            row = None
            if body["saved"]:
                title = body.get("title")
                require(isinstance(title, str) and 1 <= len(title.strip()) <= 240 and title.isprintable(),
                        "Check the title.")
                poster = str(body.get("poster") or "")
                row = dict(id=int(ident) if ident.isdigit() else ident, title=title, added=now(),
                           poster=poster if re.fullmatch(r"/(?:screen|anime)-cover/[a-zA-Z0-9_.-]+", poster) else "",
                           format="MOVIE" if body.get("movie") is True else "TV")
            self.store.put("collection", ident, row)
            return row or {}
        if route == "batch":
            episodes = body.get("episodes")
            require(isinstance(episodes, list) and 1 <= len(episodes) <= 100, "Send up to 100 episodes.")
            numbers = set(integer(n, 1, 9999, "episode") for n in episodes)
            for episode in sorted(numbers):
                spec = dict(title=body.get("title"), kind="episode", season=body.get("season"),
                            episode=episode, animeId=body.get("animeId"), seriesYear=body.get("seriesYear"),
                            bulk=True)
                self.requests.create(spec)
            return dict(count=len(numbers))
        if route == "request":
            return self.requests.create(body)
        if route in ("cancel_request", "retry_request"):
            return self.requests.change(ident, route == "cancel_request")
        if route == "check":
            return self.preflight(self.lookup(ident))
        if route == "confirm":
            return self.confirm(body["ticket"])
        if route == "progress":
            if ident not in self.library:
                self.streams.resolve(ident)
            p, d = float(body["position"]), float(body["duration"])
            require(0 <= p <= d <= 604800, "Invalid position")
            record = core.progress(p, d, body["done"] is True)
            if not d:  # The manual watched toggle has no playback clock.
                record["done"] = body["done"] is True
            self.store.put("history", ident, dict(record, updated=now()))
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
            require(self.sources.get(ident)["enabled"], "Enable this source before retrying.")
            feed = self.store.all("snapshots").get(ident)
            if feed:
                self.store.put("snapshots", ident, dict(feed, due=0, failures=0))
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
        cover = entry.get("art")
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
            image = media.still(entry, wide)
            tmp = cache.with_suffix("." + secrets.token_hex(8))
            tmp.write_bytes(image)
            tmp.replace(cache)
            return image
