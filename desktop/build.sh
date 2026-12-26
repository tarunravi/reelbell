#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
blood --version | grep -F 'blood 0.0.23 '
out="$PWD/.build"
app="$out/Cuehouse.app"
mkdir -p "$app/Contents/"{MacOS,Resources} "$out/Cuehouse.iconset"
(
  cd core
  blood test
  blood build cue --release --emit staticlib --emit-header "$out/cue.h" -o "$out/libcue.a"
)
cp mac/Info.plist "$app/Contents/"
cp ../static/cue.svg "$app/Contents/Resources/"
xcrun swift Icon.swift
iconutil -c icns "$out/Cuehouse.iconset" -o "$app/Contents/Resources/Cuehouse.icns"
compile() {
  xcrun swiftc -swift-version 5 -target arm64-apple-macosx15.0 -O -import-objc-header "$out/cue.h" "$@" "$out/libcue.a"
}
compile mac/*.swift -o "$app/Contents/MacOS/Cuehouse"
codesign --force --sign - "$app"
codesign --verify --strict "$app"
if [[ ${1:-} == test ]]; then
  compile mac/Connection.swift tests/Check.swift -o "$out/check"
  python3 tests/fixture.py "$out/check" "${@:2}"
fi
