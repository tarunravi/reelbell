"""Single-household request ledger. Only an explicit request can authorize a transfer."""
import re
import threading
import time

from manifest import words
from services import Hold, key, label, require


def now():
    return int(time.time())


def integer(value, low, high, field):
    require(isinstance(value, (str, int)) and re.fullmatch(r"\d{1,4}", str(value))
            and low <= int(value) <= high, f"Check {field}. Expected {low} to {high}.")
    return int(value)


EPISODE = re.compile(r"\bs(\d{1,3})e(\d{1,4})\b")
YEAR = re.compile(r"\b(?:19|20)\d\d\b")
RES = re.compile(r"\b(2160p|1080p|720p)\b")
QUALITY = ("any", "1080p", "720p", "2160p")


def identify(title):
    """Extract a conservative identity. Extra title words must never match as a prefix."""
    text = words(re.sub(r"(?i)\.(mkv|mp4)$", "", title))
    ep = EPISODE.search(text)
    res = RES.search(text)
    boundary = ep or res
    prefix = text[:boundary.start()].strip() if boundary else text
    years = [m for m in YEAR.finditer(prefix) if m.start()]
    year = years[-1] if years else None
    if year and (not ep or year.end() == len(prefix)):
        prefix = prefix[:year.start()].strip()
    return dict(title=prefix, season=int(ep[1]) if ep else None, episode=int(ep[2]) if ep else None,
                quality=res[1] if res else None, year=int(year[0]) if year else None)


def matches(request, meta):
    if meta["title"] != words(request["title"]):
        return False
    if request.get("year") and request["year"] != meta["year"]:
        return False
    if request.get("seriesYear") and meta["year"] and request["seriesYear"] != meta["year"]:
        return False
    if request["quality"] != "any" and request["quality"] != meta["quality"]:
        return False
    kind = request["kind"]
    if kind == "series":
        return meta["episode"] and meta["season"] >= request["season"]
    if kind == "episode":
        return (request["season"], request["episode"]) == (meta["season"], meta["episode"])
    return meta["episode"] is None


def public_request(record):
    return {k: record[k] for k in ("id", "title", "year", "season", "episode", "animeId", "seriesYear", "quality", "kind",
                                   "state", "message", "updated", "release", "parent", "nextCheck", "attempts", "bulk")
            if k in record}


def rank(row):
    resolution = identify(row["title"])["quality"]
    return (not row["route"], QUALITY.index(resolution) if resolution else 4, -row["seeds"], row["id"])


class Requests:
    def __init__(self, app):
        self.app = app
        self.store = app.store
        self.guard = threading.RLock()
        self.signal = threading.Event()
        # Recover a crash after recording intent without repeating an uncertain submission.
        for r in self.rows().values():
            if r["state"] == "checking":
                self.save(r, "review", "Interrupted while checking. Inspect the queue before retrying.")
        self.reconcile()

    def rows(self):
        return self.store.all("requests")

    def list(self):
        return sorted(map(public_request, self.rows().values()), key=lambda r: -r["updated"])

    def save(self, r, state, message, delay=None):
        r.update(state=state, message=message, updated=now(), nextCheck=now()+delay if delay else None)
        self.store.put("requests", r["id"], r)
        return public_request(r)

    def create(self, body, parent=None, ranked=None):
        selected = body.get("offerId")
        if selected is not None:
            require(isinstance(selected, str), "Check the selection.")
            offer = self.app.lookup(selected)
            self.app.sources.validate(offer)
            params = dict(title=offer["title"], kind="any", quality="any", selected=offer)
            ident = key(("selected", selected))
        else:
            title = body.get("title")
            require(isinstance(title, str) and 2 <= len(title.strip()) <= 160
                    and words(title) and title == label(title), "Provide a title with 2 to 160 characters.")
            kind = body.get("kind") or "any"
            quality = body.get("quality") or "any"
            require(kind in ("movie", "episode", "series", "any") and quality in QUALITY,
                    "Choose movie, series or episode and a supported quality.")
            params = dict(title=title.strip(), kind=kind, quality=quality)
            if kind in ("series", "episode"):
                season = body.get("season")
                if season in (None, "") and kind == "series":
                    season = 1
                params["season"] = integer(season, 0, 999, "season")
                if kind == "episode":
                    params["episode"] = integer(body.get("episode"), 1, 9999, "episode")
                else:
                    require(body.get("episode") in (None, ""), "Choose episode for a single episode.")
            else:
                require(all(body.get(k) in (None, "") for k in ("season", "episode")),
                        "Select episode or series for a season request.")
            if body.get("year") not in (None, ""):
                params["year"] = integer(body["year"], 1900, 2099, "year")
            if kind == "any":
                ep = EPISODE.search(words(title))
                if ep and words(title).endswith(ep[0]):
                    params.update(kind="episode", title=words(title)[:ep.start()].strip(),
                                  season=int(ep[1]), episode=integer(ep[2], 1, 9999, "episode"))
                    require(params["title"], "Enter the series name.")
            identity = ("title", words(params["title"]), params["kind"], params.get("year"),
                        params.get("season"), params.get("episode"), quality)
            if params["kind"] == "episode":
                anime_id = body.get("animeId")
                if anime_id is not None:
                    require(type(anime_id) is int and 1 <= anime_id <= 2**31 - 1, "Check the anime ID.")
                    params["animeId"] = anime_id
                if body.get("seriesYear") not in (None, ""):
                    params["seriesYear"] = integer(body["seriesYear"], 1900, 2099, "series year")
                    require(params.get("year", params["seriesYear"]) == params["seriesYear"],
                            "Check the series year.")
                # Keep old request IDs stable while distinguishing same-name adaptations.
                if "animeId" in params or "seriesYear" in params:
                    identity += (params.get("animeId"), params.get("seriesYear"))
            ident = key(identity)
            if kind == "episode" and body.get("bulk") is True:
                params["bulk"] = True
        if ranked:
            params["ranked"] = ranked
        with self.guard:
            old = self.rows().get(ident)
            if old and (old["state"] != "cancelled" or parent):
                return public_request(old)
            if parent:
                params["parent"] = parent
            r = dict(id=ident, **params)
            response = self.save(r, "checking", "Checking your library and matching sources.")
            self.signal.set()
            return response

    def change(self, ident, cancel):
        with self.guard:
            r = self.rows().get(ident)
            require(r, "Request not found.")
            require(r["state"] in ("waiting", "failed", "review"),
                    "Only pending requests can be changed. Check the queue for active transfers.")
            if cancel:
                for child in self.rows().values():
                    if child.get("parent") == ident and child["state"] in ("waiting", "review", "failed", "checking"):
                        self.save(child, "cancelled", "Series monitoring stopped.")
                return self.save(r, "cancelled", "Monitoring stopped. Existing transfers are unchanged.")
            existing = [(key, job) for key, job in self.store.all("jobs").items() if job.get("request") == ident]
            if len(existing) == 1 and existing[0][1]["state"] == "Held · media verification failed":
                digest, job = existing[0]
                self.store.put("jobs", digest, dict(job, state="Transferring"))
                return self.save(r, "transferring", "Rechecking the downloaded file. No new transfer.")
            require(not existing, "Transfer already recorded. Review the client before taking action.")
            if not r.get("selected"):
                r.pop("ranked", None)
            response = self.save(r, "checking", "Checking again.")
            self.signal.set()
            return response

    def reconcile(self):
        with self.guard:
            rows = self.rows()
            for job in self.store.all("jobs").values():
                r = rows.get(job.get("request"))
                if not r:
                    continue
                state, message = {
                    "Ready": ("ready", "Verified and available in your library."),
                    "Transferring": ("transferring", "Sent to qBittorrent. Playback follows file verification.")
                }.get(job["state"], ("review", job["state"]))
                if job["state"] == "Held · media verification failed" and job.get("verificationError"):
                    message += ". " + job["verificationError"] + " Retry checks the same file."
                if r["state"] != state or r["message"] != message:
                    self.save(r, state, message)

    def in_library(self, r):
        for item in self.app.library.values():
            ep = EPISODE.search(item["episode"].lower())
            meta = dict(title=words(item["title"]), year=int(item["year"]) if str(item["year"]).isdigit() else None,
                        season=int(ep[1]) if ep else None, episode=int(ep[2]) if ep else None,
                        quality=identify(item["path"].stem)["quality"])
            if matches(r, meta):
                return True
        return False

    def episodes(self, r, choices):
        pairs = sorted({(m["season"], m["episode"]) for _, m in choices})
        added = 0
        for season, episode in pairs:
            params = dict(title=r["title"], kind="episode", season=season, episode=episode, quality=r["quality"])
            if r.get("year"):
                params["year"] = r["year"]
            if self.in_library(params):
                continue
            before = self.rows()
            child = self.create(params, parent=r["id"])
            if child["id"] not in before:
                added += 1
            if added >= 3:
                break
        return self.save(r, "waiting", f"Monitoring from season {r['season']}. "
                         f"{len(pairs)} matching episodes found, {added} new requests this check.", 900)

    def options(self, r, candidates):
        seen = set()
        for batch in range(2):
            if batch:
                if r["kind"] != "episode" or r.get("parent") or not r.get("animeId"):
                    return
                candidates = self.app.find_episode(r, alternatives=True)
            for option in candidates:
                route = option.get("route")
                if route and route not in seen:
                    seen.add(route)
                    yield option
                    if len(seen) >= 12:
                        return

    def process(self, ident):
        with self.guard:
            r = self.rows().get(ident)
            if not r or r["state"] != "checking":
                return
        try:
            selected = r.get("selected")
            if not selected and r["kind"] != "series" and self.in_library(r):
                with self.guard:
                    if self.rows()[ident]["state"] == "checking":
                        self.save(r, "ready", "Already in your library.")
                return
            if r.get("parent") or r.get("bulk"):
                active = [j for j in self.store.all("jobs").values() if j["state"] == "Transferring"]
                require(len(active) < 3, "Series transfer limit reached. Wait for a transfer to finish.")
            if r.get("ranked"):
                candidates = r["ranked"]
            elif selected:
                candidates = [selected]
            else:
                single = r["kind"] == "episode" and not r.get("parent")
                if single:
                    # The mapped matcher already verified title, episode and resolution.
                    # Comparing its release numbers to the display numbers would discard
                    # absolute episodes and episodes belonging to another season scheme.
                    choices = [(o, identify(o["title"])) for o in self.app.find_episode(r)]
                    if r.get("year"):
                        choices = [(o, m) for o, m in choices if m["year"] == r["year"]]
                else:
                    offers = self.app.recent() if r.get("parent") else []
                    if not any(matches(r, identify(o["title"])) for o in offers):
                        offers = self.app.search(r["title"])
                    choices = [(o, identify(o["title"])) for o in offers]
                    choices = [(o, m) for o, m in choices if matches(r, m)]
                with self.guard:
                    if self.rows()[ident]["state"] != "checking":
                        return
                    if not r.get("seriesYear") and len({m["year"] for _, m in choices}) > 1:
                        return self.save(r, "review", "Several years match. Choose a specific release or specify a year.")
                    if r["kind"] == "series":
                        return self.episodes(r, choices)
                    if not choices:
                        return self.save(r, "waiting", "No exact match yet. Checking again in 15 minutes.", 900)
                    candidates = [o for o, _ in choices]
                    if not single:
                        candidates.sort(key=rank)
            candidate = candidates[0]
            require(candidate["route"], candidate.get("reason") or "No usable metadata. Choose a different release.")
            r["release"] = candidate["title"]
            # Retry metadata only. Never substitute a manual selection or retry a client write.
            first_error = None
            r["attempts"] = []
            for option in self.options(r, candidates):
                with self.guard:
                    if self.rows()[ident]["state"] != "checking":
                        return
                    r["release"] = option["title"]
                    self.save(r, "checking", f"Checking {option.get('source', 'release')} · attempt {len(r['attempts'])+1}")
                try:
                    ticket = self.app.preflight(option)["ticket"]
                    r["release"] = option["title"]
                    break
                except Hold as err:
                    first_error = first_error or err
                    r["attempts"].append(dict(source=option.get("source", ""), title=option["title"], reason=str(err)))
            else:
                if not selected and r.get("attempts") and any(
                        "metadata from peers" in a["reason"] for a in r["attempts"]):
                    with self.guard:
                        if self.rows()[ident]["state"] == "checking":
                            r.pop("ranked", None)
                            self.save(r, "waiting", "No usable metadata from peers. Retrying in 15 minutes.", 900)
                    return
                raise first_error or Hold("No eligible releases. Choose a different file.")
            with self.guard:
                if self.rows()[ident]["state"] != "checking":
                    return
                self.app.confirm(ticket, ident)
                self.save(r, "transferring", "Sent to qBittorrent. Playback follows file verification.")
        except Exception as exc:
            with self.guard:
                if self.rows()[ident]["state"] != "checking":
                    return
                msg = str(exc) if isinstance(exc, Hold) else "Connection failed. Check sources and qBittorrent, then retry."
                if msg.startswith("Series transfer limit"):
                    self.save(r, "waiting", msg, 300)
                else:
                    self.save(r, "review" if isinstance(exc, Hold) else "failed", msg)
                self.reconcile()

    def run(self):
        while True:
            self.signal.clear()
            with self.guard:
                for r in self.rows().values():
                    if r["state"] == "waiting" and r["nextCheck"] and r["nextCheck"] <= now():
                        self.save(r, "checking", "Checking for new matches.")
                pending = [r["id"] for r in self.rows().values() if r["state"] == "checking"]
            for ident in pending:
                self.process(ident)
            self.signal.wait(15)
