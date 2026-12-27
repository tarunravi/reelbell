"""Rank candidate listings only. The request and file verification steps still apply."""
import re

from manifest import words
import core
from requests_db import QUALITY, integer
from services import Hold, label, require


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
    r"live ?action|remake|recut|"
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


def _selector(title, aliases, season, episode, absolute, year):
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
    return names, season, episode, absolute, year


def rank_releases(rows, title, *, aliases=(), season=None, episode=None, absolute=None, year=None):
    """Return exact matches in preference order. Never infer an absolute number from a season."""
    return _rank(rows, *_selector(title, aliases, season, episode, absolute, year))


def find_releases(find, title, *, aliases=(), season=None, episode=None, absolute=None, year=None, quality="any", alternatives=False):
    """Search the configured sources again only if their first page has no seeded match.

    A popular show's unqualified search often fills the result limit with newer episodes.
    More specific queries are retrieval hints. They never replace exact release validation.
    """
    selector = _selector(title, aliases, season, episode, absolute, year)
    names, season, episode, absolute, year = selector
    require(quality in QUALITY, "Choose a supported quality.")
    require(len(title.strip()) >= 2 and label(title) == title, "Enter a title with 2 to 160 characters.")
    if not names:
        return []
    queries = [title]
    if absolute is not None:
        queries.append(f"{title} {absolute}")
    if episode is not None:
        queries.append(f"{title} S{season:02d}E{episode:02d}")
    if absolute is not None and absolute < 100:
        queries.append(f"{title} {absolute:03d}")
    if episode is None and absolute is None and year:
        queries.append(f"{title} {year}")

    # Use at most one alternate spelling from the title's trusted catalog metadata.
    alternate = next((a for a in aliases if words(a) and words(a) != words(title)
                      and 2 <= len(a.strip()) <= 160 and a == label(a)
                      and _series(words(a), season) in names), None)
    if alternate:
        queries.append(alternate)
    if alternatives and episode:
        queries = [f"{title} S{season:02d}E{episode:02d}"]
        if absolute:
            queries.insert(0, f"{alternate or title} {absolute:02d}")
            queries.append(f"{title} {absolute:02d}")
        if alternate:
            queries.append(alternate)
    found = {}
    for query in dict.fromkeys(queries):
        if len(query) > 160:
            continue
        try:
            rows = find(query)
        except (Hold, OSError):
            if not found:
                raise
            continue
        ranked = _rank(rows, *selector)
        if quality != "any":
            ranked = [row for row in ranked if row["quality"] == quality]
        if ranked and not alternatives and any(row.get("seeds") != 0 for row in ranked):
            # Preserve unseeded matches as fallbacks after trying more specific queries.
            ids = {row["id"] for row in ranked}
            return sorted(ranked, key=lambda row: row.get("seeds") == 0) + [
                row for ident, row in found.items() if ident not in ids]
        for row in ranked:
            found.setdefault(row["id"], row)
    return list(found.values())


def _rank(rows, names, season, episode, absolute, year):
    choices, years = {}, set()
    for row in rows:
        if not row.get("route", row.get("checkable")) or row["id"] in choices:
            continue
        raw = re.sub(r"(?i)\.(?:mp4|mkv)$", "", row["title"])
        # A leading uploader tag is common. Never discard a season, batch or format marker.
        group = re.match(r"^\[([^\]]{1,48})\]\s*", raw)
        if group:
            prefix = words(group[1])
            if not (OTHER.search(prefix) or SEASON.search(prefix) or YEAR.match(prefix)):
                raw = raw[group.end():]
        raw, separator, alternate = raw.partition("|")
        if separator and _series(words(alternate), season) not in names:
            continue
        text = words(raw)
        name = max((n for n in names if text == n or text.startswith(n + " ")), key=len, default=None)
        if not name:
            continue
        suffix = text[len(name):].strip()
        # A broadcast edition tag can precede the absolute episode. Keep the
        # original listing intact for manifest validation and reject ranges.
        tv_version = absolute is not None and suffix.startswith(("tv ver ", "tv version "))
        if tv_version:
            suffix = suffix.split(" ", 2)[2]
            if not ABSOLUTE.match(suffix):
                continue
        match = _match(suffix, season, episode, absolute, year)
        if not match:
            continue
        identity, date, quality = match
        if date:
            years.add(date)
        seeds = row.get("seeds", 0)
        details = [identity, quality if quality != "Unknown" else "Resolution unknown",
                   f"{seeds} seeder" + ("" if seeds == 1 else "s") if seeds else "No seeders reported"]
        if tv_version:
            details.append("TV version")
        choices[row["id"]] = dict(row, quality=quality, reason=" · ".join(details))

    if episode is None and absolute is None and not year and len(years) > 1:
        return []  # The request must specify which film to use.

    return core.release_order(choices.values(), lambda row: AVC.search(words(row["title"])))
