"""Conservative canonical BitTorrent v1 subset."""
import hashlib
import re
import urllib.parse

from services import Hold, require


def decode(data):
    cursor = 0
    nodes = 0
    info_hash = None

    def read(depth):
        nonlocal cursor, nodes, info_hash
        nodes += 1
        if depth > 10 or nodes > 8000:
            raise ValueError
        token = data[cursor:cursor + 1]
        cursor += 1
        if token == b"i":
            end = data.index(b"e", cursor)
            value = data[cursor:end]
            if not re.fullmatch(rb"0|-?[1-9][0-9]{0,17}", value):
                raise ValueError
            cursor = end + 1
            return int(value)
        if token in (b"l", b"d"):
            obj = [] if token == b"l" else {}
            last = None
            while data[cursor:cursor + 1] != b"e":
                if token == b"l":
                    obj.append(read(depth + 1))
                else:
                    k = read(depth + 1)
                    if not isinstance(k, bytes) or (last is not None and k <= last):
                        raise ValueError
                    last = k
                    begin = cursor
                    obj[k] = read(depth + 1)
                    if depth == 0 and k == b"info":
                        info_hash = hashlib.sha1(data[begin:cursor]).hexdigest()
            cursor += 1
            return obj
        end = data.index(b":", cursor - 1, cursor + 8)
        length = data[cursor - 1:end]
        if not re.fullmatch(rb"0|[1-9][0-9]*", length):
            raise ValueError
        cursor = end + 1 + int(length)
        if cursor > len(data):
            raise ValueError
        return data[end + 1:cursor]

    obj = read(0)
    if cursor != len(data):
        raise ValueError
    return obj, info_hash


def words(s):
    return re.sub(r"[\W_]+", " ", s.casefold()).strip()


def manifest(data, release):
    reason = "Held · needs one matching MP4 or MKV with complete v1 metadata"
    try:
        require(0 < len(data) <= 8 * 1024**2, reason)
        root, digest = decode(data)
        require(set(root) <= {b"announce", b"announce-list", b"comment", b"created by",
                              b"creation date", b"encoding", b"info"}, reason)
        trackers = ([root[b"announce"]] if root.get(b"announce") else []) + [t for tier in root.get(b"announce-list", []) for t in tier]
        for tracker in trackers:
            parsed = urllib.parse.urlsplit(tracker.decode("ascii"))
            require(parsed.scheme in {"http", "https", "udp"} and parsed.hostname
                    and not parsed.username and not parsed.fragment, reason)
        info = root[b"info"]
        require(b"files" not in info, "This release has multiple files. Choose a single video instead.")
        require(set(info) <= {b"length", b"name", b"pieces", b"piece length", b"private",
                              b"source", b"name.utf-8"}, reason)
        require(info.get(b"name.utf-8", info[b"name"]) == info[b"name"], reason)
        name = info[b"name"].decode("utf8")
        require(re.fullmatch(r"[\w\[][\w .()'\[\]+-]{0,205}\.(?:mp4|mkv)", name, re.I)
                and ".." not in name and len(name.encode()) <= 240, reason)
        stem = words(name[:-4])
        expected = re.sub(r"(?i)\.(?:mkv|mp4)$", "", release["title"])
        require(stem and stem == words(expected), "The video name differs from the listing. Choose another release.")
        require(not re.search(r"\bs\d+e\d+(?: ?e\d+| \d{1,3}\b)|\b(?:pack|complete season)\b", stem)
                and not re.search(r"\b(?:exe|scr|bat|cmd|com|lnk|zip|rar|iso|js|sh|dll|msi|ps1)\b", stem)
                and len(re.findall(r"s\d+e\d+", stem)) <= 1, reason)
        size, piece, pieces = info[b"length"], info[b"piece length"], info[b"pieces"]
        require(type(size) is int and 0 < size <= 64 * 1024**3 and release["size"] in (0, size)
                and type(piece) is int and 16384 <= piece <= 16777216 and not piece & (piece - 1)
                and type(pieces) is bytes and len(pieces) == 20 * ((size + piece - 1) // piece), reason)
        return digest, name, size
    except (TypeError, ValueError, KeyError, AttributeError, IndexError):
        raise Hold(reason) from None
