"""Read-only setup checks for the private settings page."""
import os
import re
from urllib.parse import urlsplit

from services import Hold, Qbit, require


def _endpoint(base):
    if not base:
        return ""
    try:
        address = urlsplit(base)
        require(address.scheme in ("http", "https") and address.hostname
                and address.username is None and not address.query and not address.fragment
                and not re.search(r"[\s\\]", base) and address.port != 0)
        host = address.hostname
        port = address.port or (443 if address.scheme == "https" else 80)
        if os.getenv("QBIT_TRUST_LOOPBACK") == "1":
            require(host in ("127.0.0.1", "::1"))
        return f'{address.scheme}://{"[" + host + "]" if ":" in host else host}:{port}'
    except (ValueError, Hold):
        return None


def _test(base):
    # Separate cookie jar. Do not log in, inspect jobs or mutate the transfer client
    # when trusted loopback already permits the read-only version call.
    client = Qbit()
    require(client.base == base, "Server configuration changed. Restart Cuehouse.")
    try:
        if os.getenv("QBIT_TRUST_LOOPBACK") != "1":
            client.login()
        version = client.call("/api/v2/app/version", raw=True, timeout=5).strip()
    except Exception:
        raise Hold("Check the WebUI port and server login settings, then test again.") from None
    require(re.fullmatch(rb"v5\.\d{1,3}\.\d{1,3}(?:\.\d{1,3})?", version),
            "Expected qBittorrent 5. Check the WebUI address and client version.")
    return version.decode("ascii")


def action(app, route, body):
    require(route in ("connection_status", "connection_test"),
            "Unknown connection action.")
    require(body == {}, "Only the configured connection can be checked.")
    base = app.q.base
    endpoint = _endpoint(base)
    if route == "connection_test":
        require(endpoint, "Set a valid QBIT_URL on the server and restart Cuehouse.")
        return dict(endpoint=endpoint, version=_test(base))

    sources = app.sources.list()
    enabled = [row["id"] for row in sources if row["enabled"]]
    snapshots = app.store.all("snapshots")
    indexes = [row for row in app.streams.list() if row["kind"] == "index"]
    return dict(endpoint=endpoint, vpn=app.directory.status()["vpn"] is True,
                feeds=dict(total=len(sources), enabled=len(enabled),
                           errors=sum(bool(snapshots.get(i, {}).get("error")) for i in enabled)),
                indexes=dict(total=len(indexes), errors=sum(bool(row["error"]) for row in indexes)))
