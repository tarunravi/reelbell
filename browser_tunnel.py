"""Optional, socket-activated HTTPS transport for the Mac player.

Only accept connections from the owner's private Unix socket. The supervisor enters
the VPN namespace and drops privileges before passing us the listening descriptor.
Browser TLS is end-to-end. All name lookups and TCP connections use the VPN device.
"""
import os
import re
import select
import socket
import threading
from contextlib import closing

from services import Hold, require
from sources import _address
from vpn_stream import _connect, _resolve

LIMIT = threading.BoundedSemaphore(36)


def destination(header):
    match = re.fullmatch(rb"CONNECT ([a-zA-Z0-9.-]{1,253}):443 HTTP/1\.[01]", header.split(b"\r\n", 1)[0])
    require(match)
    return _address("https://" + match[1].decode("ascii")).hostname


def tunnel(client):
    with client:
        client.settimeout(12)
        try:
            header = bytearray()
            while not header.endswith(b"\r\n\r\n"):
                chunk = client.recv(4096)
                require(chunk and len(header) + len(chunk) <= 16384)
                header.extend(chunk)
            host = destination(header)
            for ip in _resolve(host, 5)[:3]:
                try:
                    upstream = _connect(ip, 7)
                    break
                except OSError:
                    continue
            else:
                raise OSError
        except (Hold, OSError, ValueError, KeyError):
            client.sendall(b"HTTP/1.1 502 Unavailable\r\nConnection: close\r\n\r\n")
            return
        with closing(upstream):
            client.sendall(b"HTTP/1.1 200 Connection established\r\n\r\n")
            client.settimeout(40)
            upstream.settimeout(40)
            while True:
                ready, _, _ = select.select((client, upstream), (), (), 120)
                if not ready:
                    return
                for source in ready:
                    chunk = source.recv(65536)
                    if not chunk:
                        return
                    (client if source is upstream else upstream).sendall(chunk)


def worker(client):
    try:
        tunnel(client)
    except (OSError, ValueError):
        pass
    finally:
        LIMIT.release()


def serve(listener):
    require(os.getuid() != 0 and listener.family == socket.AF_UNIX)
    listener.settimeout(60)
    while True:
        try:
            client, _ = listener.accept()
        except socket.timeout:
            if threading.active_count() == 1:
                return
            continue
        if LIMIT.acquire(blocking=False):
            threading.Thread(target=worker, args=(client,), daemon=True).start()
        else:
            client.close()


if __name__ == "__main__":
    with socket.socket(fileno=0) as listener:
        serve(listener)
