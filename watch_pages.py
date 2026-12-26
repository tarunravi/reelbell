"""Confirm a configured watch page by its public title. No embed or media URLs."""
import html
import json
from pathlib import Path
import re

from services import require, label
from sources import _address


def slug(value):
    return re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")


def episode_page(title, episode):
    from vpn_stream import request

    require(isinstance(title, str) and 2 <= len(title) <= 140 and label(title) == title)
    require(type(episode) is int and 1 <= episode <= 9999)
    path = Path(__file__).with_name("watch.json")
    if not path.exists():
        return {}
    config = json.loads(path.read_text())
    host = config["host"]
    require(_address("https://" + host).hostname == host)
    name = slug(title)
    if len(name) < 2:
        return {}
    url = f"https://{host}/watch/{name}/ep-{episode}"
    with request(url, timeout=6) as response:
        if response.status != 200 or response.headers.get_content_type() != "text/html":
            return {}
        raw = response.read(32768).decode("utf-8", "replace")
    found = re.search(r"<title\b[^>]*>([^<]{1,350})</title>", raw, re.I)
    if not found:
        return {}
    heading = slug(html.unescape(found[1]))
    prefix = slug(config.get("titlePrefix", ""))
    if prefix:
        heading = heading.removeprefix(prefix + "-")
    expected = f"{name}-episode-{episode}"
    if heading != expected and not heading.startswith(expected + "-"):
        return {}
    return dict(name=label(config["name"]), url=url)
