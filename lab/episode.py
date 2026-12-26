"""Fictional Orbit Seven fixtures. No HTTP, torrent engine or real library."""
import json
import os
from pathlib import Path
import re
import sqlite3
import stat
import subprocess
import xml.etree.ElementTree as ET
from dataclasses import dataclass

FEEDS = {"North Pier": "pier.invalid", "Lantern": "lantern.invalid"}
TITLE = re.compile(r"Orbit Seven S01E([0-9]{2}) 1080p")
LIMIT = 8 * 1024 * 1024  # fixture bytes
RETRIES = (60, 120, 240)


class Hold(ValueError):
    """A policy decision requires review, not an automatic retry."""


def guard(condition, reason):
    if not condition:
        raise Hold(reason)


def parse(feed, xml):
    """Accept only the tiny, generated RSS profile used in these tests."""
    guard(feed in FEEDS and len(xml) <= 16384 and xml.isascii() and "<!" not in xml,
          "unsupported feed or document")
    root = ET.fromstring(xml)
    items = root.findall("channel/item")
    guard(root.tag == "rss" and len(root.findall("channel")) == 1 and len(items) <= 50,
          "invalid feed")
    for item in items:
        if len(item.findall("title")) != 1 or len(item.findall("enclosure")) != 1:
            continue
        title, link = item.find("title"), item.find("enclosure")
        match = TITLE.fullmatch(title.text or "")
        if len(title) or not match or int(match[1]) == 0:
            continue
        # Each fake enclosure ID refers to a predefined local manifest, never a URL to fetch.
        release = re.fullmatch(r"https://" + re.escape(FEEDS[feed]) + r"/([a-z0-9-]+)\.torrent",
                               link.get("url", ""))
        if release and link.get("type") == "application/x-bittorrent":
            yield "S01E" + match[1], release[1]


@dataclass(frozen=True)
class File:
    name: str
    size: int
    regular: bool = True
    index: int = 0


def choose(episode, files):
    guard(files and len(files) == 1, "missing metadata or extra files")
    file = files[0]
    # Deny all subdirectories, alternate suffixes, links and unusual characters.
    stem = f"Orbit.Seven.{episode}.1080p."
    guard(file.name in {stem + "mp4", stem + "mkv"}, "unexpected path or episode")
    guard(file.regular and file.index == 0 and 0 < file.size <= LIMIT, "invalid entry")
    return file


@dataclass
class ClientRow:
    tag: str
    release: str
    files: tuple
    stopped: bool = True
    priority: int = 1
    completed: bool = False


class FakeClient:
    def __init__(self):
        self.rows, self.starts = [], []

    def add_stopped(self, tag, release, files):
        self.rows.append(ClientRow(tag, release, files))

    def start(self, row):
        row.stopped = False
        self.starts.append(row.tag)


def next_retry(tries, now):
    return now + RETRIES[tries] if tries < len(RETRIES) else None


@dataclass(frozen=True)
class FeedCheck:
    """A persisted schedule. A null due time means the owner must resume polling."""
    attempts: int
    failures: int
    due: int | None
    last_good: int | None
    baseline_pending: bool


class Watch:
    """One simulated season subscription. Only the first open sets follow preferences."""

    def __init__(self, path, *, watched_through=0, baseline=False):
        guard(type(watched_through) is int and 0 <= watched_through <= 99, "invalid season position")
        self.db = sqlite3.connect(path)
        self.db.row_factory = sqlite3.Row
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS subscription (
                id INTEGER PRIMARY KEY CHECK(id=1), watched_through INTEGER NOT NULL
            );
            CREATE TABLE IF NOT EXISTS feeds (
                feed TEXT PRIMARY KEY, attempts INTEGER NOT NULL DEFAULT 0,
                failures INTEGER NOT NULL DEFAULT 0, due INTEGER DEFAULT 0,
                last_good INTEGER, baseline_pending INTEGER NOT NULL
            );
            CREATE TABLE IF NOT EXISTS episodes (
                episode TEXT PRIMARY KEY, state TEXT NOT NULL CHECK(state IN ('backlog','review','announced'))
            );
            CREATE TABLE IF NOT EXISTS offers (
                episode TEXT, release TEXT, feed TEXT, PRIMARY KEY(episode,release,feed)
            );
            CREATE TABLE IF NOT EXISTS jobs (
                episode TEXT PRIMARY KEY, release TEXT, name TEXT, size INTEGER,
                state TEXT, tries INTEGER DEFAULT 0, due INTEGER DEFAULT 0
            );
        """)

        with self.db:
            self.db.execute("INSERT OR IGNORE INTO subscription VALUES (1,?)", (watched_through,))
            self.db.executemany("INSERT OR IGNORE INTO feeds(feed,baseline_pending) VALUES (?,?)",
                                [(name, baseline) for name in FEEDS])
        self.watched_through = self.db.execute("SELECT watched_through FROM subscription").fetchone()[0]

    def schedule(self, feed):
        guard(feed in FEEDS, "unknown feed")
        row = self.db.execute("""SELECT attempts,failures,due,last_good,baseline_pending
                                 FROM feeds WHERE feed=?""", (feed,)).fetchone()
        return FeedCheck(row["attempts"], row["failures"], row["due"], row["last_good"],
                         bool(row["baseline_pending"]))

    def resume(self, feed, now):
        """Explicit owner action. Retain last success, total attempts and pending baseline."""
        with self.db:
            changed = self.db.execute("""UPDATE feeds SET due=?, failures=0
                                         WHERE feed=? AND due IS NULL""", (now, feed))
            guard(changed.rowcount == 1, "feed is not on hold")

    def check(self, feed, now, xml):
        """Commit the supplied response, notification rows and timer as one observation."""
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            state = self.schedule(feed)
            if state.due is None or now < state.due:
                return []
            try:
                if xml is None:
                    raise TimeoutError
                entries = list(parse(feed, xml))
            except (TimeoutError, ET.ParseError, Hold):
                self.db.execute("""UPDATE feeds SET attempts=attempts+1, failures=failures+1,
                                   due=? WHERE feed=?""", (next_retry(state.failures, now), feed))
                return []
            # A failed first poll leaves the age of recovered listings unknown.
            # Attempts survives manual resume, which clears consecutive failures.
            new = self._record(feed, entries, state.baseline_pending,
                               delayed=state.baseline_pending and state.attempts > 0)
            self.db.execute("""UPDATE feeds SET attempts=attempts+1, failures=0, due=?,
                               last_good=?, baseline_pending=0 WHERE feed=?""", (now + 900, now, feed))
            return new

    def poll(self, feed, xml, *, baseline=False):
        """Supply a single snapshot directly for file tests without advancing a clock."""
        with self.db:
            return self._record(feed, list(parse(feed, xml)), baseline)

    def _record(self, feed, entries, baseline, *, delayed=False):
        new = []
        for ep, release in entries:
            self.db.execute("INSERT OR IGNORE INTO offers VALUES (?,?,?)", (ep, release, feed))
            status = "announced"
            if int(ep[-2:]) <= self.watched_through:
                status = "backlog"
            elif baseline:
                status = "review" if delayed else "backlog"
            # A late baseline or a second release must never replace the first decision.
            inserted = self.db.execute("INSERT OR IGNORE INTO episodes VALUES (?,?)",
                                       (ep, status))
            if inserted.rowcount and status == "announced":
                new.append(ep)
        return new

    def pending_review(self):
        return [r[0] for r in self.db.execute(
            "SELECT episode FROM episodes WHERE state='review' ORDER BY episode")]

    def resolve_review(self, ep, *, include):
        """Show the episode as available or dismiss it. Neither starts a job."""
        guard(type(include) is bool, "choose include or dismiss")
        with self.db:
            result = self.db.execute("UPDATE episodes SET state=? WHERE episode=? AND state='review'",
                                     ("announced" if include else "backlog", ep))
            guard(result.rowcount == 1, "no pending review")

    def gaps(self):
        """Missing listings after the initial watched position, up to the latest seen."""
        seen = {int(row[0][-2:]) for row in self.db.execute("SELECT episode FROM episodes")}
        return [f"S01E{i:02d}" for i in range(self.watched_through + 1, max(seen, default=0))
                if i not in seen]

    def job(self, ep):
        return self.db.execute("SELECT * FROM jobs WHERE episode=?", (ep,)).fetchone()

    def begin(self, ep, manifests, client):
        if self.job(ep) or self.db.execute(
                "SELECT 1 FROM episodes WHERE episode=? AND state!='announced'", (ep,)).fetchone():
            return False
        choices = self.db.execute("SELECT DISTINCT release FROM offers WHERE episode=?", (ep,)).fetchall()
        guard(len(choices) == 1, "missing or competing releases")
        release = choices[0][0]
        files = manifests.get(release)
        file = choose(ep, files)
        with self.db:
            won = self.db.execute(
                "INSERT OR IGNORE INTO jobs(episode,release,name,size,state) VALUES (?,?,?,?,'checking')",
                (ep, release, file.name, file.size)).rowcount
        if won:
            client.add_stopped("lab-" + ep, release, files)
        # Discard the response to model a crash just after the client accepted.
        return bool(won)

    def transition(self, ep, state, tries=0, due=0):
        with self.db:
            self.db.execute("UPDATE jobs SET state=?, tries=?, due=? WHERE episode=?",
                            (state, tries, due, ep))

    def inspect(self, ep, client, now):
        job = self.job(ep)
        if job["state"] not in ("checking", "downloading") or now < job["due"]:
            return
        matches = [row for row in client.rows if row.tag == "lab-" + ep]
        if not matches:
            n = job["tries"]
            due = next_retry(n, now)
            if due is None:
                self.transition(ep, "owner review")
            else:
                self.transition(ep, job["state"], n + 1, due)
            return
        try:
            guard(len(matches) == 1, "ambiguous client ownership")
            row = matches[0]
            guard(row.release == job["release"], "different release")
            guard(choose(ep, row.files) == File(job["name"], job["size"]), "manifest changed")
            guard(row.priority == 1, "selection mismatch")
            if job["state"] == "checking":
                guard(row.stopped and not row.completed, "unexpected start")
                client.start(row)
                self.transition(ep, "downloading")
            else:
                self.transition(ep, "verifying" if row.completed else "downloading")
        except Hold:
            self.transition(ep, "owner review")
            raise

    def verify(self, ep, staging):
        job = self.job(ep)
        guard(job["state"] == "verifying", "download incomplete")
        try:
            data = read_staged(staging, job["name"], job["size"])
            probe(data, Path(job["name"]).suffix)
        except (OSError, ValueError, KeyError, subprocess.SubprocessError):
            self.transition(ep, "quarantined")
            return
        self.transition(ep, "watchable")


def read_staged(staging, name, size):
    # The manifest permits only one plain filename. Keep the directory and file pinned.
    directory = os.open(staging, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        guard(os.listdir(directory) == [name], "unexpected staging contents")
        flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
        with os.fdopen(os.open(name, flags, dir_fd=directory), "rb") as media:
            st = os.fstat(media.fileno())
            guard(stat.S_ISREG(st.st_mode) and st.st_nlink == 1 and st.st_size == size,
                  "unexpected file type, link or size")
            data = media.read(size + 1)
            guard(len(data) == size, "changed length")
            return data
    finally:
        os.close(directory)


def probe(data, suffix):
    """Check an in-memory synthetic sample. The only input protocol allowed is stdin."""
    result = subprocess.run([
        "ffprobe", "-v", "error", "-protocol_whitelist", "pipe", "-format_whitelist",
        "mov,matroska", "-threads", "1", "-count_frames", "-show_entries",
        "format=format_name,duration:format_tags=major_brand:stream=codec_type,codec_name,nb_read_frames",
        "-of", "json", "pipe:0"
    ], input=data, capture_output=True, check=True, timeout=8)
    guard(not result.stderr, "decoder errors")
    report = json.loads(result.stdout)
    fmt, streams = report["format"], report["streams"]
    family = fmt["format_name"].split(",")[0]
    if suffix == ".mp4":
        guard(family == "mov" and fmt["tags"]["major_brand"] in {"isom", "mp41", "mp42"},
              "wrong MP4 container")
    else:
        guard(family == "matroska", "wrong MKV container")
    guard(0 < float(fmt["duration"]) <= 2, "invalid fixture duration")
    guard(sorted((s["codec_type"], s["codec_name"]) for s in streams)
          == [("audio", "aac"), ("video", "h264")], "unexpected streams")
    guard(all(int(s["nb_read_frames"]) > 0 for s in streams), "undecodable stream")
