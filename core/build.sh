#!/usr/bin/env bash
set -euo pipefail
src=$(cd "$(dirname "$0")" && pwd)
cache=$(cd "$src/../.." && pwd)/.cache/blood
arch=${1:-$(uname -m)}
case "$arch" in aarch64|x86_64) ;; *) exit 2 ;; esac
out=$cache/$arch
mkdir -p "$out" "$cache/tmp" "$cache/home"
export BLOOD_CPU=generic TMPDIR=$cache/tmp BLOOD_JOBS=${BLOOD_JOBS:-2} BLOOD_NO_VERDICT_CACHE=1
compiler=$(command -v blood || echo "$cache/home/.blood/bin/blood")
export HOME=$cache/home
"$compiler" --version | grep -F 'blood 0.0.23 '
work=$(mktemp -d "$TMPDIR/build.XXXXXXXX")
trap 'rm -rf "$work"' EXIT
cp "$src"/*.blood "$work/"
cd "$work"
"$compiler" check
"$compiler" lint
"$compiler" test --engine native --release
target=()
cc=(clang)
run=()
if [[ $arch != "$(uname -m)" ]]; then
    [[ $arch == x86_64 ]] || exit 2
    export X=$cache/cross
    export XDG_CACHE_HOME=$cache/generic-cache
    export LD_LIBRARY_PATH="$X/usr/lib/aarch64-linux-gnu${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
    mkdir bin
    cat >bin/clang <<'WRAPPER'
#!/bin/bash
exec /usr/bin/clang --ld-path="$X/usr/bin/x86_64-linux-gnu-ld" --sysroot="$X" --gcc-toolchain="$X/usr" "$@"
WRAPPER
    chmod +x bin/clang
    cp bin/clang bin/clang-18
    export PATH=$work/bin:$X/usr/bin:$PATH
    target=(--target x86_64-linux-gnu)
    cc=(clang --target=x86_64-linux-gnu)
    run=(qemu-x86_64 -cpu Nehalem -L "$X/usr/x86_64-linux-gnu")
fi
"$compiler" build cuehouse --release --emit cdylib "${target[@]}" --emit-header cuehouse.h -o libcuehouse.so
"${cc[@]}" -I. "$src/smoke.c" -L. -lcuehouse -Wl,-rpath,'$ORIGIN' -o smoke
"${run[@]}" ./smoke
mv cuehouse.h libcuehouse.so smoke "$out/"
echo "ABI smoke passed in $out"
