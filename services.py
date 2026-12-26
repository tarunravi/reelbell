"""Server-only adapters. No remote response bodies or transport errors go to the UI."""
import hashlib
from http.cookiejar import CookieJar
import json
import os
import re
import secrets
import threading
import time
import urllib.parse as url
import urllib.request as http
from pathlib import Path


class Hold(Exception):
    pass


def require(ok, message="Unexpected service response"):
    if not ok:
        raise Hold(message)


def key(value):
    return hashlib.sha256(str(value).encode()).hexdigest()[:32]


def label(value):
    s = str(value or "")
    if re.search(r"[/\\]|://|[?&=]|[a-zA-Z0-9]{32,}|[\x00-\x1f]", s):
        return "Private entry"
    return s[:220]


class NoRedirect(http.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


class Client:
    def __init__(self, name):
        self.name = name
        self.base = os.getenv(name + "_URL", "").rstrip("/")
        self.opener = http.build_opener(http.ProxyHandler({}), NoRedirect(),
                                        http.HTTPCookieProcessor(CookieJar()))

    def secret(self, field):
        path = os.environ.get(self.name + "_" + field + "_FILE")
        require(path, "Missing service credentials")
        value = Path(path).read_text().strip()
        require(value, "Missing service credentials")
        return value

    def call(self, path, fields=None, *, raw=False, multipart=None, timeout=15):
        require(self.base.startswith(("http://", "https://")), "Service is not configured")
        headers = {"Referer": self.base + "/"}
        data = None
        if multipart is not None:
            boundary = secrets.token_hex(24)
            headers["Content-Type"] = "multipart/form-data; boundary=" + boundary
            prefix = ("--" + boundary + '\r\nContent-Disposition: form-data; name="').encode()
            data = b"".join(prefix + k.encode() + b'"\r\n\r\n' + str(v).encode() +
                            b"\r\n" for k, v in fields.items())
            data += (prefix + b'torrents"; filename="selected.torrent"\r\n'
                     b'Content-Type: application/x-bittorrent\r\n\r\n' + multipart +
                     b"\r\n--" + boundary.encode() + b"--\r\n")
        elif fields is not None:
            data = url.urlencode(fields).encode()
        request = http.Request(self.base + path, data, headers)
        with self.opener.open(request, timeout=timeout) as response:
            body = response.read(32 * 1024**2 + 1)
        require(len(body) <= 32 * 1024**2, "Response too large")
        return body if raw else json.loads(body)


class Qbit(Client):
    def __init__(self):
        super().__init__("QBIT")
        self.lock = threading.Lock()

    def login(self):
        if os.getenv("QBIT_TRUST_LOOPBACK") == "1":
            address = url.urlsplit(self.base)
            require(address.scheme in {"http", "https"} and address.hostname in {"127.0.0.1", "::1"}
                    and address.username is None and not address.query and not address.fragment,
                    "Local client mode requires a loopback address")
            # Only use this with a client already configured to trust local callers.
            # Its API still decides whether each request is authorized.
            self.check_version()
            return
        require(self.call("/api/v2/auth/login", {"username": self.secret("USERNAME"),
                "password": self.secret("PASSWORD")}, raw=True).strip() == b"Ok.", "Client login failed")

    def jobs(self):
        return self.call("/api/v2/torrents/info")

    def check_version(self):
        version = self.call("/api/v2/app/version", raw=True).strip()
        require(version.startswith(b"v5."), "Needs qBittorrent 5")


    def metadata(self, uri):
        """Ask qBittorrent 5.3 for metadata only, never a remote URL or a transfer."""
        require(re.fullmatch(r"magnet:\?xt=urn:btih:[0-9a-f]{40}", uri), "Invalid magnet identity")
        args = {"source": uri}
        for attempt in range(15):
            with self.lock:
                if not attempt:
                    self.login()
                try:
                    result = self.call("/api/v2/torrents/fetchMetadata", args, timeout=6)
                    if result.get("info", {}).get("files") or result.get("files"):
                        return self.call("/api/v2/torrents/saveMetadata", args, raw=True, timeout=6)
                except Exception:
                    raise Hold("Magnet metadata unavailable. Check qBittorrent 5.3 or choose a file release.") from None
            time.sleep(1)
        raise Hold("No metadata from peers yet. Retry later or choose another release.")

    def add(self, data, tag, folder):
        result = self.call("/api/v2/torrents/add",
                           dict(stopped="true", paused="true", autoTMM="false",
                                savepath=folder, tags=tag, contentLayout="NoSubfolder",
                                skip_checking="false"), raw=True, multipart=data)
        if result.strip() != b"Ok.":
            result = json.loads(result)
            require(len(result.get("added_torrent_ids", [])) == 1, "Submission uncertain · check the queue")

    def start(self, digest, tag, folder, name, size):
        for attempt in range(8):
            rows = [j for j in self.jobs() if j["hash"] == digest or tag in j["tags"].split(", ")]
            if rows and rows[0]["state"] not in ("checkingDL", "checkingResumeData"):
                break
            time.sleep(.35)
        message = "Stopped job did not match · inspect in client"
        require(len(rows) == 1, message)
        j = rows[0]
        require(j["hash"] == digest and j["tags"] == tag and j["state"] == "stoppedDL"
                and j["save_path"].rstrip("/") == folder and not j["auto_tmm"]
                and j["total_size"] == size and j["downloaded"] == j["completed"] == 0
                and j["progress"] == 0 and j["amount_left"] == size, message)
        files = self.call("/api/v2/torrents/files?hash=" + digest)
        require(len(files) == 1 and files[0]["index"] == 0 and files[0]["name"] == name
                and files[0]["size"] == size and files[0]["priority"] == 1
                and files[0]["progress"] == 0, message)
        # Recheck ownership after reading files, just before the only start call.
        matches = [r for r in self.jobs() if r["hash"] == digest]
        require(len(matches) == 1 and all(matches[0][k] == j[k] for k in (
            "tags", "state", "save_path", "auto_tmm", "total_size", "completed",
            "downloaded", "amount_left", "progress")), message)
        self.call("/api/v2/torrents/start", {"hashes": digest}, raw=True)
