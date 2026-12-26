"""Rank candidate listings only. The request and file verification steps still apply."""
import re

from manifest import words
from requests_db import QUALITY, integer
from services import require


YEAR = re.compile(r"^(19\d\d|20\d\d)\b")
RESOLUTION = re.compile(r"\b(720p|1080p|2160p|480p|4k|1920x1080|1280x720|3840x2160)\b")
QUALITY_NAMES = {"1920x1080": "1080p", "1280x720": "720p", "3840x2160": "2160p", "4k": "2160p"}
SEASON = re.compile(
    r"\b(?:s(?:eason)? ?(\d{1,3})(?: ?e(?:p(?:isode)?)? ?| )|(\d{1,3})x|"
    r"(\d{1,3})(?:st|nd|rd|th) season (?:e(?:p(?:isode)?)? ?)?)(\d{1,4})(?:v\d+)?\b"
)
EDITION = re.compile(r" (?:s(?:eason)? ?(\d{1,3})|(\d{1,3})(?:st|nd|rd|th) season)$")
ABSOLUTE = re.compile(r"^(?:e(?:p(?:isode)?)? ?)?(\d{1,4})(?:v\d+)?\b")
MOVIE_TAG = re.compile(r"^(?:\d{3,4}p|4k|web(?:rip|dl)?|blu ?ray|b[dr]rip|hdtv|[hx] ?26[45]|hevc|av1|avc|uhd)\b")
OTHER = re.compile(
    r"\b(?:s\d+|s\d+e\d+|e\d+|ep\d*|episodes?|seasons?|complete|batch|pack|collection|specials?|"
    r"ova|oad|extras?|trailers?|preview|sample|soundtrack|ost|recap|movies?|films?|vol(?:ume)?|"
    r"exe|scr|bat|cmd|lnk|zip|rar|iso|js|sh|dll|msi|ps1|7z|avi|wmv|torrent|m2ts)\b"
)
AVC = re.compile(r"\b(?:[xh] ?264|avc)\b")


def _pair(marker):
    return int(marker[1] or marker[2] or marker[3]), int(marker[4])


def season_episode(title):
    """Read explicit season numbering; a bare episode is ambiguous without catalog context."""
    text = words(title.partition("|")[0])
    marker = SEASON.search(text)
    if marker and not SEASON.search(text, marker.end()):
        tail = text[marker.end():].lstrip()
        if not OTHER.search(tail) and not re.match(r"(?:(?:to|through|and) )?\d+\b", tail):
            return _pair(marker)


def _series(name, season):
    match = EDITION.search(name) if season is not None else None
    if not match:
        return name
    return name[:match.start()] if int(match[1] or match[2]) == season else ""


def _match(text, season, episode, absolute, year):
    """Return identity label, release year and quality, or None for an ambiguous suffix."""
    date = YEAR.match(text)
    if date:
        if year and int(date[1]) != year:
            return
        text = text[date.end():].lstrip()
    if episode is None and absolute is None:
        if (year and not date) or (text and not MOVIE_TAG.match(text)):
            return
        label = "Movie" + (" " + date[1] if date else "")
    else:
        marker = SEASON.match(text)
        if marker:
            if _pair(marker) != (season, episode):
                return
            label = f"S{season:02d}E{episode:02d}"
        else:
            marker = ABSOLUTE.match(text)
            if not marker or int(marker[1]) != absolute:
                return
            label = f"Episode {absolute}"
        text = text[marker.end():].lstrip()
        # Normalization turns "01-12", "01+12", "01.5" and "01 to 12" into tokens.
        if re.match(r"(?:(?:to|through|and) )?\d+\b", text):
            return
    if OTHER.search(text) or SEASON.search(text):
        return
    resolutions = {QUALITY_NAMES.get(q, q) for q in RESOLUTION.findall(text)}
    if len(resolutions) <= 1:
        return label, date[1] if date else None, next(iter(resolutions), "Unknown")


def rank_releases(rows, title, *, aliases=(), season=None, episode=None, absolute=None, year=None):
    """Return exact matches in preference order. Never infer an absolute number from a season."""
    require(isinstance(title, str) and words(title) and len(title) <= 160, "Check the title.")
    require(isinstance(aliases, (list, tuple)) and len(aliases) <= 20
            and all(isinstance(a, str) and len(a) <= 160 for a in aliases), "Check the alternate titles.")
    if season is not None or episode is not None:
        season = integer(season, 0, 999, "season")
        episode = integer(episode, 1, 9999, "episode")
    if absolute is not None:
        absolute = integer(absolute, 1, 9999, "absolute episode")
    if year not in (None, ""):
        year = integer(year, 1900, 2099, "year")

    names = {_series(words(name), season) for name in (title, *aliases)} - {""}
    choices, years = {}, set()
    for row in rows:
        if not row.get("route", row.get("checkable")) or row["id"] in choices:
            continue
        raw = re.sub(r"(?i)\.(?:mp4|mkv)$", "", row["title"])
        # A leading uploader tag is common. Never discard a season, batch or format marker.
        group = re.match(r"^\[([^\]]{1,48})\]\s*", raw)
        if group and not OTHER.search(words(group[1])) and not SEASON.search(words(group[1])):
            raw = raw[group.end():]
        raw, separator, alternate = raw.partition("|")
        if separator and _series(words(alternate), season) not in names:
            continue
        text = words(raw)
        name = max((n for n in names if text == n or text.startswith(n + " ")), key=len, default=None)
        if not name:
            continue
        match = _match(text[len(name):].strip(), season, episode, absolute, year)
        if not match:
            continue
        identity, date, quality = match
        if date:
            years.add(date)
        seeds = row.get("seeds", 0)
        details = [identity, quality if quality != "Unknown" else "Resolution unknown",
                   f"{seeds} seeder" + ("" if seeds == 1 else "s") if seeds else "No seeders reported"]
        choices[row["id"]] = dict(row, quality=quality, reason=" · ".join(details))

    if episode is None and absolute is None and not year and len(years) > 1:
        return []  # The request must specify which film to use.

    def score(row):
        quality = row["quality"]
        preference = QUALITY.index(quality) if quality in QUALITY else len(QUALITY)
        return preference, not AVC.search(words(row["title"])), -row.get("seeds", 0), row["id"]

    return sorted(choices.values(), key=score)
