"""Scalar policy bindings. No URLs, media or database handles cross the ABI."""
import ctypes as C
import os
from pathlib import Path
import platform
import re


def _load():
    here = Path(__file__).resolve().parent
    local = here.parents[1] / ".cache" / "blood" / platform.machine() / "libcuehouse.so"
    default = local if local.is_file() else "/usr/local/lib/libcuehouse.so"
    path = os.getenv("CUEHOUSE_CORE_LIB", default)
    if not path:
        return None
    u, d = C.c_uint64, C.c_double
    try:
        lib = C.CDLL(str(path))
        for name, result, args in (
            ("abi", u, []), ("source_key", u, [u] * 6), ("playable", u, [u]),
            ("release_key", u, [u] * 3), ("progress", u, [d, d, u]), ("resume", d, [d, d, u]),
        ):
            fn = getattr(lib, "cuehouse_" + name)
            fn.argtypes, fn.restype = args, result
        if lib.cuehouse_abi() == 1:
            return lib
    except (OSError, AttributeError):
        pass
    return None


_lib = _load()


def active():
    return _lib is not None


def _sources(rows, language, quality, failed):
    failed = set(failed)
    for row in rows:
        ok = bool(row.get("ok"))
        tried = row.get("id") in failed
        local = row.get("local", False) is True
        lang = not language or language.casefold() == (row.get("language") or "").casefold()
        match = not quality or quality.casefold() == (row.get("quality") or "").casefold()
        ms = max(0, min(2**32 - 1, row.get("ms") or 0))
        if _lib:
            key = _lib.cuehouse_source_key(ok, tried, local, lang, match, ms)
        else:
            tier = 9 if tried else 8 if not ok else 4 * (not lang) + 2 * (not local) + (not match)
            key = 1 + tier * 2**32 + ms
        yield (key, row["source"].casefold()), row


def order_sources(rows, language="", quality="", failed=()):
    """Preserve rows for diagnostics, including unhealthy and previously tried IDs."""
    return [row for _, row in sorted(_sources(rows, language, quality, failed), key=lambda pair: pair[0])]


def next_source(rows, language="", quality="", failed=()):
    """Return the best untried healthy row or None."""
    best = min(_sources(rows, language, quality, failed), key=lambda pair: pair[0], default=None)
    if best:
        (key, _), row = best
        playable = _lib.cuehouse_playable(key) if _lib else 0 < key <= 8 * 2**32
        if playable:
            return row
    return None


def _avc(row):
    title = re.sub(r"[\W_]+", " ", row["title"].casefold())
    return re.search(r"\b(?:[xh] ?264|avc)\b", title)


def release_order(rows, is_avc=_avc):
    """Sort already matched releases. is_avc(row) can reuse the host's title parser."""
    def score(row):
        height = {"1080p": 1080, "720p": 720, "2160p": 2160}.get(row["quality"], 0)
        avc, seeds = bool(is_avc(row)), row.get("seeds", 0)
        if _lib:
            return _lib.cuehouse_release_key(height, avc, seeds), row["id"]
        return (1080, 720, 2160, 0).index(height), not avc, -seeds, row["id"]

    return sorted(rows, key=score)


def progress(position, duration, ended=False):
    """Convert an ended event to a completed episode only in the final second."""
    if _lib:
        state = _lib.cuehouse_progress(position, duration, bool(ended))
    elif not 0 <= position <= duration <= 604800:
        state = 0
    else:
        state = 2 if ended and duration > 0 and position >= duration - 1 else 1
    if not state:
        raise ValueError("Invalid position")
    return dict(position=duration if state == 2 else position, duration=duration, done=state == 2)


def resume(position, duration, done=False):
    if _lib:
        return _lib.cuehouse_resume(position, duration, bool(done))
    return position if not done and 0 <= position <= duration <= 604800 else 0.0
