"""Build a static ES module worker. Only the named public files enter this bundle."""
import base64
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
STATIC = ROOT.parent / "static"
FILES = {
    "/": ("text/html; charset=utf-8", ROOT / "index.html"),
    "/site.js": ("text/javascript; charset=utf-8", ROOT / "site.js"),
    "/site.css": ("text/css; charset=utf-8", ROOT / "site.css"),
    "/cue.svg": ("image/svg+xml", STATIC / "cue.svg"),
    "/manrope.woff2": ("font/woff2", STATIC / "fonts/manrope.woff2"),
    "/manrope-license.txt": ("text/plain; charset=utf-8", STATIC / "fonts/manrope-LICENSE.txt"),
    "/courier.webp": ("image/webp", STATIC / "courier.webp"),
    "/orbit.webp": ("image/webp", ROOT / "orbit.webp"),
    "/turnout.webp": ("image/webp", ROOT / "turnout.webp"),
    "/cuehouse-roku.zip": ("application/zip", ROOT.parent / "roku/dist/Cuehouse.zip"),
}

if __name__ == "__main__":
    payload = {key: (mime, base64.b64encode(file.read_bytes()).decode())
               for key, (mime, file) in FILES.items()}
    print("const files = " + json.dumps(payload) + ";")
    print((ROOT / "worker.js").read_text())
