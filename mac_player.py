"""Optional Mac-only helper. Run with CUEHOUSE_WATCH_HOST and CUEHOUSE_SSH_HOST set."""
import json
import os
import re
import shutil
import socket
import subprocess
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

LOOPBACK = "127.0.0.1"
PORT = 19249
ORIGINS = {"http://" + host + ":19248" for host in ("cuehouse.localhost", LOOPBACK, "localhost")}
HOSTS = {"cuehouse.localhost:19249", "127.0.0.1:19249"}
CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
PROXY = os.getenv("CUEHOUSE_PLAYER_SOCKET", "/run/cuehouse-browser/https.sock")
SESSIONS = threading.BoundedSemaphore(2)
QUIET = dict(stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def configuration():
    host = os.getenv("CUEHOUSE_WATCH_HOST", "").lower()
    ssh = os.getenv("CUEHOUSE_SSH_HOST", "")
    if not (re.fullmatch(r"/run/(?:user/[0-9]+/cuehouse-https\.sock|cuehouse-browser/https\.sock)", PROXY)
            and len(host) <= 253 and re.fullmatch(
            r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}", host)
            and re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,252}", ssh)):
        raise ValueError("Set CUEHOUSE_WATCH_HOST and CUEHOUSE_SSH_HOST.")
    return host, ssh


def episode_url(body, host):
    if not isinstance(body, dict) or set(body) != {"url"} or not isinstance(body["url"], str):
        raise ValueError
    url = body["url"]
    if not re.fullmatch(r"https://" + re.escape(host) + r"/watch/[A-Za-z0-9][A-Za-z0-9_-]{0,199}/ep-[1-9][0-9]{0,4}", url):
        raise ValueError
    return url


def tunnel_args(ssh, port):
    return ["/usr/bin/ssh", "-nNT", "-oBatchMode=yes", "-oStrictHostKeyChecking=yes",
            "-oUseKeychain=no", "-oForwardAgent=no", "-oForwardX11=no", "-oExitOnForwardFailure=yes",
            "-oControlMaster=no", "-oControlPath=none", "-oConnectTimeout=6",
            "-oServerAliveInterval=15", "-oServerAliveCountMax=2",
            "-L", f"{LOOPBACK}:{port}:{PROXY}", ssh]


def browser_args(url, port, profile):
    directory = Path(profile, "Default")
    directory.mkdir(mode=0o700)
    blocked = {key: 2 for key in ("automatic_downloads", "popups", "notifications", "geolocation",
                                  "media_stream_camera", "media_stream_mic", "clipboard")}
    prefs = {"profile": {"default_content_setting_values": blocked, "password_manager_enabled": False},
             "download": {"prompt_for_download": True, "default_directory": str(Path(profile, "Downloads"))},
             "credentials_enable_service": False, "webrtc": {"ip_handling_policy": "disable_non_proxied_udp"}}
    (directory / "Preferences").write_text(json.dumps(prefs))
    # Exclude only the literal proxy IP from DNS blocking so Chrome can reach it.
    # Local destinations still go through the proxy via <-loopback>.
    return [CHROME, "--user-data-dir=" + profile, "--password-store=basic", "--use-mock-keychain",
            "--disable-background-networking", "--disable-sync", "--disable-extensions", "--disable-quic",
            "--disable-component-update", "--disable-background-mode", "--no-first-run",
            "--no-default-browser-check", "--force-webrtc-ip-handling-policy=disable_non_proxied_udp",
            "--disable-features=MediaRouter,AsyncDns,DnsOverHttps",
            f"--proxy-server=http://{LOOPBACK}:{port}", "--proxy-bypass-list=<-loopback>",
            "--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1", "--app=" + url]


def probe(ssh, port, host):
    # A bound local port alone does not establish that the remote VPN reader can connect.
    deadline = time.monotonic() + 7
    while ssh.poll() is None and time.monotonic() < deadline:
        try:
            connection = socket.create_connection((LOOPBACK, port), timeout=1)
        except ConnectionRefusedError:
            time.sleep(.1)
            continue
        with connection:
            connection.settimeout(6)
            connection.sendall(f"CONNECT {host}:443 HTTP/1.1\r\nHost: {host}:443\r\n\r\n".encode("ascii"))
            with connection.makefile("rb") as response:
                status = response.readline(256)
            if re.match(rb"HTTP/1\.[01] 200[ \r]", status) and ssh.poll() is None:
                return
            break
    raise OSError("VPN tunnel unavailable")


def stop(process):
    if process is not None and process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=4)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()


def launch(url, host, ssh):
    if not SESSIONS.acquire(blocking=False):
        return "Close a player window before opening another episode."
    profile = browser = tunnel = None

    def cleanup():
        try:
            stop(browser)
            stop(tunnel)
            if profile:
                shutil.rmtree(profile, ignore_errors=True)
        finally:
            SESSIONS.release()

    def supervise():
        try:
            while browser.poll() is None and tunnel.poll() is None:
                time.sleep(.5)
        finally:
            cleanup()

    try:
        with socket.socket() as sock:
            sock.bind((LOOPBACK, 0))
            port = sock.getsockname()[1]
        tunnel = subprocess.Popen(tunnel_args(ssh, port), **QUIET)
        probe(tunnel, port, host)
        profile = tempfile.mkdtemp(prefix="cuehouse-watch-")
        browser = subprocess.Popen(browser_args(url, port, profile), **QUIET)
        time.sleep(.3)
        if browser.poll() is not None or tunnel.poll() is not None:
            raise OSError
        threading.Thread(target=supervise, daemon=True).start()
    except (OSError, RuntimeError):
        cleanup()
        return "Could not start the private player. Check Chrome and the home VPN connection."


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def setup(self):
        super().setup()
        self.connection.settimeout(6)

    def reply(self, status, error=None):
        data = b"" if status == 204 else json.dumps({"error": error} if error else {"ok": True}).encode()
        self.send_response(status)
        if self.headers.get("Origin") in ORIGINS:
            self.send_header("Access-Control-Allow-Origin", self.headers["Origin"])
            self.send_header("Vary", "Origin")
            if status == 204:
                self.send_header("Access-Control-Allow-Methods", "POST")
                self.send_header("Access-Control-Allow-Headers", "Content-Type")
                self.send_header("Access-Control-Allow-Private-Network", "true")
        self.send_header("Content-Type", "application/json")
        self.send_header("Cache-Control", "no-store")
        if status != 204:
            self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def permitted(self):
        return (self.requestline.split()[1] == "/watch" and len(self.headers.get_all("Host", [])) == 1
                and self.headers["Host"] in HOSTS and len(self.headers.get_all("Origin", [])) == 1
                and self.headers["Origin"] in ORIGINS)

    def do_OPTIONS(self):
        if not self.permitted() or self.headers.get("Access-Control-Request-Method") != "POST":
            return self.reply(403, "Open an episode from Cuehouse.")
        self.reply(204)

    def do_POST(self):
        if not self.permitted():
            return self.reply(403, "Open an episode from Cuehouse.")
        if (len(self.headers.get_all("Content-Type", [])) != 1
                or self.headers.get_content_type() != "application/json"):
            return self.reply(415, "Expected JSON.")
        try:
            if ("Transfer-Encoding" in self.headers or len(self.headers.get_all("Content-Length", [])) != 1
                    or not re.fullmatch(r"[1-9][0-9]{0,2}", self.headers["Content-Length"])):
                raise ValueError
            size = int(self.headers["Content-Length"])
            raw = self.rfile.read(size)
            if len(raw) != size:
                raise ValueError
            host, ssh = self.server.config
            url = episode_url(json.loads(raw.decode("utf-8")), host)
        except (ValueError, OSError):
            return self.reply(400, "Choose an episode from the configured provider.")
        error = launch(url, host, ssh)
        self.reply(503 if error else 200, error)


if __name__ == "__main__":
    config = configuration()
    with ThreadingHTTPServer((LOOPBACK, PORT), Handler) as server:
        server.config = config
        server.serve_forever()
