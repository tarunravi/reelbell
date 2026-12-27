"""Private, direct-video stream indexes. All reads go through the supplied VPN reader."""
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from itertools import zip_longest
import json
import re
import secrets
import time
from urllib.parse import unquote

import episode_guide
import stream_languages
from picks import RESOLUTION, QUALITY_NAMES
from requests_db import integer
from services import Hold, key, require
from sources import _address

MAX_INDEXES = 6
MAX_RESULTS = 8
MAX_LINKS = 256
WAIT_SECONDS = 16
IDLE_SECONDS = 600
FAILED = "Stream indexes didn’t respond. Try again shortly."
MANIFEST = "Use a public HTTPS index address ending in /manifest.json without a query."


def _json(read, endpoint, limit):
    _address(endpoint)
    raw = read(endpoint, limit)
    require(isinstance(raw, bytes) and 0 < len(raw) <= limit)
    data = json.loads(raw.decode("utf-8-sig"))
    require(isinstance(data, dict))
    return data


def _routes(data):
    resources = data.get("resources")
    require(isinstance(resources, list))
    routes = set()
    for resource in resources[:64]:
        if resource == "stream":
            resource = {}
        elif not isinstance(resource, dict) or resource.get("name") != "stream":
            continue
        types = resource.get("types", data.get("types"))
        prefixes = resource.get("idPrefixes", data.get("idPrefixes", ["tt"]))
        if not isinstance(types, list) or not isinstance(prefixes, list):
            continue
        for kind in ("movie", "series"):
            if kind in types and "tt" in prefixes:
                routes.add(kind)
        if "series" in types and "tt" in prefixes and ("idPrefixes" in resource or "idPrefixes" in data):
            routes.add("mapped-imdb")
        for prefix in ("anilist", "kitsu", "tmdb"):
            if prefix in prefixes or prefix + ":" in prefixes:
                if "movie" in types:
                    routes.add(prefix + "-movie")
                if prefix == "tmdb":
                    continue
                for kind in ("series", "anime"):
                    if kind in types:
                        routes.add(prefix + "-" + kind)
    require(routes)
    return sorted(routes)


def _selection(body):
    """Only a source's declared catalog type determines a lookup. Never infer IDs from titles."""
    ident = body.get("id")
    if type(ident) is int and 0 < ident < 10**10:
        ident = str(ident)
    if not isinstance(ident, str):
        return
    imdb = re.fullmatch(r"tt[0-9]{7,10}", ident)
    if "season" not in body and "episode" not in body:
        if imdb:
            return "movie", ident, ""
        if re.fullmatch(r"[1-9][0-9]{0,8}", ident):
            return "anilist-movie", f"anilist:{ident}", ""
        return
    season = integer(body.get("season"), 0, 999, "season")
    episode = integer(body.get("episode"), 1, 9999, "episode")
    label = f"S{season:02d}E{episode:02d}"
    if imdb:
        return "series", f"{ident}:{season}:{episode}", label
    if re.fullmatch(r"[1-9][0-9]{0,9}", ident):
        return "anilist", f"anilist:{ident}:{episode}", label


def _resource(routes, kind):
    if kind in ("anilist-movie", "kitsu-movie", "tmdb-movie"):
        return "movie" if kind in routes else None
    if kind in ("anilist", "kitsu"):
        return next((k for k in ("series", "anime") if kind + "-" + k in routes), None)
    if kind == "mapped-imdb":
        return "series" if "mapped-imdb" in routes else None
    return kind if kind in routes else None


def _alternatives(video, season, deadline, catalog=None):
    _, ident, *numbers = video.split(":")
    try:
        mapping = episode_guide.guide(ident, timeout=max(0, deadline - time.monotonic()))
    except Hold:
        return []
    if not numbers:
        if not mapping.get("movie"):
            return []
        alternatives = []
        if mapping["imdb"]:
            alternatives.append(("movie", mapping["imdb"]))
        if mapping["kitsu"]:
            alternatives.append(("kitsu-movie", f"kitsu:{mapping['kitsu']}"))
        if mapping["tmdb"]:
            alternatives.append(("tmdb-movie", f"tmdb:{mapping['tmdb']}"))
        return alternatives
    number, = numbers
    episode = mapping["episodes"].get(number)
    # A completely empty guide can still carry a verified entry-level Kitsu ID.
    # Only use local numbering within a finished first-season catalog entry.
    if not mapping["episodes"] and mapping["kitsu"] and int(season) == 1 and catalog is not None:
        with catalog.lock:
            entry = next((r for r in catalog.known_rows() if r.get("id") == int(ident)), None)
        if (entry and entry.get("status") == "FINISHED" and entry.get("format") in ("TV", "ONA", "OVA")
                and type(entry.get("episodes")) is int and 1 <= int(number) <= entry["episodes"]):
            return [("kitsu", f"kitsu:{mapping['kitsu']}:{number}")]
    if not episode or int(number) not in (episode["episode"], episode.get("absolute")):
        return []
    alternatives = []
    # Kitsu follows the AniList entry's numbering. IMDb always uses season-local numbers.
    if mapping["kitsu"]:
        alternatives.append(("kitsu", f"kitsu:{mapping['kitsu']}:{number}"))
    local_match = episode["season"] == int(season) and episode["episode"] == int(number)
    absolute_match = int(season) == 1 and episode.get("absolute") == int(number)
    if mapping["imdb"] and (local_match or absolute_match):
        alternatives.append(("mapped-imdb", f"{mapping['imdb']}:{episode['season']}:{episode['episode']}"))
    return alternatives


def _direct(item):
    if not isinstance(item, dict) or not isinstance(item.get("url"), str):
        return False
    hints = item.get("behaviorHints", {})
    if not isinstance(hints, dict):
        return False
    try:
        raw = _address(item["url"]).path.lower()
    except Hold:
        return False
    # Use the same raw suffix as the relay. Encoded extensions must not change playback paths.
    hls = raw.endswith(".m3u8")
    # Some indexes mark a direct MP4 as server-only (e.g. no browser CORS).
    # Require two explicit format signals. No upstream headers are forwarded.
    filename = hints.get("filename")
    mp4 = raw.endswith(".mp4") and isinstance(filename, str) and filename.lower().endswith(".mp4")
    for fields in (item, hints):
        if fields.get("notWebReady", False) is not False and not (
                (hls or mp4) and fields is hints and fields["notWebReady"] is True):
            return False
        for field in fields:
            name = field.lower().replace("-", "").replace("_", "")
            if name.startswith(("proxy", "drm", "license")) or name.endswith("headers") or name in {
                "infohash", "fileidx", "ytid", "externalurl", "sources", "cookies", "cookie", "torrent",
                "magnet", "referer", "referrer", "authorization", "useragent", "origin", "keysystem"
            }:
                return False
    mime = item.get("mimeType", item.get("contentType", ""))
    if not isinstance(mime, str):
        return False
    mime = mime.partition(";")[0].strip().lower()
    if hls:
        return mime in ("", "application/vnd.apple.mpegurl", "application/x-mpegurl",
                        "application/mpegurl", "audio/mpegurl", "audio/x-mpegurl")
    if mime and mime != "video/mp4":
        return False
    # Extensionless endpoints require an explicit media hint. The player still probes the bytes.
    path = unquote(raw).lower()
    if path.endswith(".mp4"):
        return True
    leaf = path.rsplit("/", 1)[-1]
    if not leaf or "." in leaf:
        return False
    if re.search(r"/(?:embed|watch|page|player|playlist|torrent|magnet|hls)(?:/|$)", path):
        return False
    return mime == "video/mp4" or hints.get("notWebReady") is False


def _captions(item):
    """Keep only same-host WebVTT sidecars. Labels never come from provider markup."""
    from media import LANGUAGES
    address = _address(item["url"])
    rows = item.get("subtitles")
    if not isinstance(rows, list):
        return ()
    result = {}
    for row in rows[:32]:
        if not isinstance(row, dict) or row.keys() & {"headers", "proxyHeaders", "cookies"}:
            continue
        lang = row.get("lang") or row.get("language")
        if not isinstance(lang, str) or not re.fullmatch("[a-z]{2,3}", lang):
            continue
        try:
            parsed = _address(row.get("url"))
        except Hold:
            continue
        if parsed.hostname != address.hostname or not parsed.path.lower().endswith(".vtt"):
            continue
        result[row["url"]] = (lang, LANGUAGES.get(lang, "English" if lang == "en" else lang.upper()))
    return tuple((url, lang, name) for url, (lang, name) in result.items())[:12]


def _choices(data):
    streams = data.get("streams")
    require(isinstance(streams, list))
    choices = {}
    for item in streams[:80]:
        if not _direct(item) or item["url"] in choices:
            continue
        # Only canonical tags from these untrusted strings can reach the UI.
        text = " ".join(value[:128] for name in ("title", "name", "description", "language", "lang")
                        if isinstance(value := item.get(name), str)).casefold()
        if re.search(r"\b(?:you must sign in|sign in to|subscription required|requires? a subscription|"
                     r"setup required|configuration required|please configure|configure (?:this|the) add-?on)\b", text):
            continue
        resolutions = {QUALITY_NAMES.get(q, q) for q in RESOLUTION.findall(text)}
        if re.search(r"\b360p\b", text):
            resolutions.add("360p")
        quality = next(iter(resolutions)) if len(resolutions) == 1 else ""
        tags = []
        if re.search(r"\b(?:sub(?:bed|s|titles?)?|legendad[oa]s?)\b", text):
            tags.append("Sub")
        if re.search(r"\b(?:dub(?:bed|s)?|dublad[oa]s?)\b", text):
            tags.append("Dub")
        language = " + ".join(tags)
        if re.search(r"\b(?:legendad|dublad)[oa]s?\b", text):
            language += " · PT"
        choices[item["url"]] = (quality, language, _captions(item), re.sub(r"https?://\S+", "", text))
        if len(choices) == 40:
            break
    return choices


def _matching(choices, prefs, row):
    selected = {}
    for link, (quality, language, captions, text) in (choices or {}).items():
        if prefs:
            result = stream_languages.select(text, captions, prefs, stream_languages.provider(row))
            if not result:
                continue
            language, captions = result
        selected[link] = quality, language, captions
        if len(selected) == MAX_RESULTS:
            break
    return selected


class Indexes:
    """The owning Streams lock guards all state except a VPN read outside the lock."""
    def __init__(self, owner, limit):
        self.owner = owner
        self.limit = limit
        self.pool = ThreadPoolExecutor(max_workers=3, thread_name_prefix="stream-index")
        self.pending = {}
        self.catalog = None
        self.cache = {}
        self.links = {}

    def configure(self, row):
        address = _address(row["url"])
        require(address.path.endswith("/manifest.json") and "?" not in row["url"], MANIFEST)
        try:
            data = _json(self.owner.read, row["url"], self.limit)
            require(not data.get("behaviorHints", {}).get("configurationRequired"))
            routes = _routes(data)
        except Exception:
            raise Hold("Couldn’t load this index. Check the VPN and use a compatible stream manifest.") from None
        row.update(routes=routes, revision=secrets.token_hex(8), items={}, error="")

    def discard(self, source):
        self.cache = {k: v for k, v in self.cache.items() if k[0] != source}
        self.links = {k: v for k, v in self.links.items() if v[0][0] != source}

    def _prune(self, now):
        self.cache = {k: v for k, v in self.cache.items() if now - v[0] < (120 if v[1] else 8)}
        self.links = {k: v for k, v in self.links.items() if v[1] > now}

    def current(self):
        with self.owner.lock:
            self._prune(time.monotonic())
            return [dict(v[3]) for v in self.links.values()]

    def caption(self, ident, index):
        with self.owner.lock:
            self._prune(time.monotonic())
            if ident in self.links:
                tracks = self.links[ident][4]
                if 0 <= index < len(tracks):
                    return tracks[index][0]
        raise Hold("Subtitle track unavailable.")

    def resolve(self, ident):
        with self.owner.lock:
            now = time.monotonic()
            self._prune(now)
            if ident in self.links:
                target, _, link, row, captions = self.links.pop(ident)
                self.links[ident] = (target, now + IDLE_SECONDS, link, row, captions)
                return link

    def _fetch(self, row, target):
        source, kind, video = target
        endpoint = row["url"][:-len("manifest.json")] + f"stream/{kind}/{video}.json"
        try:
            choices = _choices(_json(self.owner.read, endpoint, self.limit))
        except Exception:
            choices = None
        with self.owner.lock:
            self.pending.pop(target, None)
            active = self.owner.store.all("streams").get(source)
            if active and active.get("revision") == row["revision"]:
                if choices is not None:
                    # A fresh response supersedes any retired signed link for this exact video.
                    self.links = {k: v for k, v in self.links.items() if v[0] != target or v[2] in choices}
                self.cache.pop(target, None)
                self.cache[target] = (time.monotonic(), choices)
                if len(self.cache) > 64:
                    del self.cache[next(iter(self.cache))]

    def _schedule(self, row, target, refresh, now):
        """Called with the owner lock. Each attempted endpoint counts against the same limits."""
        source = row["id"]
        cached = self.cache.get(target)
        if cached and (not refresh or now - cached[0] < 5):
            return
        if target in self.pending:
            return self.pending[target]
        if (len(self.pending) < MAX_INDEXES and sum(k[0] == source for k in self.pending) < 2
                and sum(k[0] == source and now - v[0] < 5 for k, v in self.cache.items()) < 6):
            self.pending[target] = self.pool.submit(self._fetch, row, target)
            return self.pending[target]

    def _targets(self, kind, video, body, prefs):
        # Give every index its own ordered queue under a single deadline. A slow
        # native index must not block another provider that only accepts Kitsu.
        deadline = time.monotonic() + WAIT_SECONDS
        with self.owner.lock:
            sources = {k: r for k, r in self.owner.store.all("streams").items() if r["kind"] == "index"
                       and k == body.get("index", k)
                       and (not prefs or stream_languages.provider(r) in (None, *prefs.values()))}
        queues = {source: [(kind, video)] for source in sources}
        attempted = {source: [] for source in sources}
        pending = {}
        alternate_kinds = {"anilist": ("kitsu", "mapped-imdb"),
                           "anilist-movie": ("movie", "kitsu-movie", "tmdb-movie")}.get(kind, ())
        while queues and time.monotonic() < deadline:
            need_mapping = False
            with self.owner.lock:
                now = time.monotonic()
                self._prune(now)
                active = self.owner.store.all("streams")
                for source, queue in list(queues.items()):
                    row, tried = sources[source], attempted[source]
                    if source in pending and not pending[source].done():
                        continue
                    pending.pop(source, None)
                    if (active.get(source, {}).get("revision") != row["revision"]
                            or (tried and _matching(self.cache.get(tried[-1], (0, None))[1], prefs, row))):
                        del queues[source]
                        continue
                    while queue:
                        prefix, candidate = queue.pop(0)
                        resource = _resource(row["routes"], prefix)
                        if not resource:
                            continue
                        if prefix in ("kitsu", "anilist") and resource == "series" and prefix + "-anime" in row["routes"]:
                            queue.insert(0, (prefix + "-anime", candidate))
                        target = (source, "anime" if resource.endswith("-anime") else resource, candidate)
                        tried.append(target)
                        task = self._schedule(row, target, body.get("refresh"), now)
                        if task:
                            pending[source] = task
                            break
                        if _matching(self.cache.get(target, (0, None))[1], prefs, row):
                            del queues[source]
                            break
                    else:
                        if any(_resource(row["routes"], k) for k in alternate_kinds):
                            need_mapping = True
                        else:
                            del queues[source]
            if need_mapping:
                alternatives = _alternatives(video, body.get("season"), deadline, self.catalog)
                for queue in queues.values():
                    queue.extend(alternatives)
                alternate_kinds = ()
            elif pending:
                wait(pending.values(), timeout=max(0, deadline - time.monotonic()), return_when=FIRST_COMPLETED)
        ordered = sorted(sources, key=lambda s: sources[s]["name"].casefold())
        return [(attempted[s], sources[s]) for s in ordered]

    def lookup(self, body, prefs=None, notes=None):
        selection = _selection(body)
        if not selection:
            return []
        kind, video, code = selection
        title = body.get("title")
        require(isinstance(title, str) and 0 < len(title.strip()) <= 160, "Check the title.")
        year = body.get("year")
        year = integer(year, 1900, 2099, "year") if year not in (None, "") else ""
        targets = self._targets(kind, video, body, prefs)
        groups = []
        with self.owner.lock:
            now = time.monotonic()
            for attempts, row in targets:
                name = row["name"]
                if not attempts:
                    if notes is not None:
                        notes.append(name + " · no compatible episode ID" if code else name + " · no compatible film ID")
                    continue
                # A valid empty response is still useful if the next endpoint failed.
                for target in reversed(attempts):
                    _, choices = self.cache.get(target, (0, None))
                    if choices is not None:
                        break
                else:
                    if notes is not None:
                        notes.append(name + " · no response")
                    continue
                results = []
                groups.append(results)
                for link, (quality, language, captions) in _matching(choices, prefs, row).items():
                    ident = key((target, link, language, captions))
                    item = dict(id=ident, title=title, source=name, kind="Stream", episode=code,
                                year=year, language=language, quality=quality)
                    if captions:
                        counts = {}
                        item["captions"] = []
                        for _, lang, label in captions:
                            counts[lang] = number = counts.get(lang, 0) + 1
                            track_name = label if number == 1 else f"{label} · {number}"
                            item["captions"].append(dict(language=lang, label=track_name))
                    self.links.pop(ident, None)
                    self.links[ident] = (target, now + IDLE_SECONDS, link, item, captions)
                    results.append(item)
                if not results and notes is not None:
                    notes.append(name + (" · no language match" if choices else " · no direct video"))
            while len(self.links) > MAX_LINKS:
                del self.links[next(iter(self.links))]
        require(notes is not None or not any(a for a, _ in targets) or groups, FAILED)
        # Let each index offer one candidate before filling the remaining probe slots.
        return [row for batch in zip_longest(*groups) for row in batch if row]
