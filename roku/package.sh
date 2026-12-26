#!/bin/sh
set -eu
cd "$(dirname "$0")"
PATH="$PWD/node_modules/.bin:$PATH"
bsc --project bsconfig.json
# brs can report an interpreter error without a nonzero exit code.
output=$(brs components/Model.brs components/Library.brs components/CueScene.brs components/Player.brs tests/model.brs)
printf '%s\n' "$output"
printf '%s\n' "$output" | grep -Fxq 'PASS Cuehouse fixtures'
python3 - <<'PY'
from pathlib import Path
from zipfile import ZipFile, ZipInfo, ZIP_DEFLATED
from hashlib import sha256
from xml.etree import ElementTree

paths = [Path("manifest")]
for folder, extensions in (("source", [".brs"]), ("components", [".xml", ".brs"]),
                           ("images", [".png"]), ("fonts", [".ttf"])):
    paths.extend(sorted(p for p in Path(folder).iterdir() if p.suffix in extensions))
paths.append(Path("fonts/dm-sans-LICENSE"))
for p in paths:
    assert p.is_file() and not p.is_symlink(), p
    if p.suffix == ".xml":
        for script in ElementTree.parse(p).iter("script"):
            assert Path(script.attrib["uri"][5:]) in paths
    if p.suffix == ".ttf":
        assert p.read_bytes()[:4] == b"\x00\x01\x00\x00"
for line in paths[0].read_text().splitlines():
    if "=pkg:/" in line:
        assert Path(line.split("=pkg:/")[1]) in paths
target = Path("dist/Cuehouse.zip")
target.parent.mkdir(exist_ok=True)
with ZipFile(target, "w") as z:
    for p in paths:
        z.writestr(ZipInfo(p.as_posix()), p.read_bytes(), compress_type=ZIP_DEFLATED)
with ZipFile(target) as z:
    assert z.testzip() is None and {"manifest", "source/main.brs"} <= set(z.namelist())
print(target, target.stat().st_size, "bytes", sha256(target.read_bytes()).hexdigest())
PY
