"""Video feed adapters for two JSON layouts. Endpoints come from the user's sources."""
import json
import re
import urllib.parse as url
from services import Hold, require


def magnet(value):
    if isinstance(value, str) and re.fullmatch("[0-9a-fA-F]{40}", value):
        return "magnet:?xt=urn:btih:" + value.lower()
    return ""


def video_list(source, query, read):
    endpoint = source["url"]
    if query:
        endpoint = url.urljoin(endpoint, "/q.php?") + "?" + url.urlencode({"q": query, "cat": "200"})
    rows = json.loads(read(endpoint))
    require(isinstance(rows, list), "Expected a list of videos.")
    for row in rows[:200]:
        if not isinstance(row, dict) or not str(row.get("category", "")).startswith("2"):
            continue
        if not row.get("name") or str(row.get("id", "")) == "0":
            continue
        yield dict(title=row["name"], seeds=row.get("seeders", 0), size=row.get("size", 0),
                   link=magnet(row.get("info_hash")))


def movie_list(source, query, read):
    endpoint = source["url"]
    if query:
        endpoint += ("&" if "?" in endpoint else "?") + url.urlencode({"query_term": query})
    payload = json.loads(read(endpoint))
    require(isinstance(payload, dict) and isinstance(payload.get("data"), dict),
            "Expected a movie list. Check the endpoint.")
    data = payload["data"]
    if data.get("movie_count") == 0:
        return
    require(isinstance(data.get("movies"), list), "No movie list in the source response.")
    for movie in data["movies"][:100]:
        if not isinstance(movie, dict) or not movie.get("title") or not movie.get("year"):
            continue
        for cut in movie.get("torrents") or []:
            if not isinstance(cut, dict):
                continue
            title = f"{movie['title']} ({movie['year']}) {cut.get('quality','')} {cut.get('type','')}"
            yield dict(title=title.strip(), size=cut.get("size_bytes", 0), seeds=cut.get("seeds", 0),
                       link=magnet(cut.get("hash")) or cut.get("url"))


ADAPTERS = {"video-list": video_list, "movie-list": movie_list}
