# Cuehouse policy library

Run from the app directory on Linux with [Blood 0.0.23](https://github.com/anomalyco/blood/releases/tag/v0.0.23), Clang 18 and Python 3.11+. Put the compiler on PATH or install it under the private HOME `.cache/blood/home`. The build cache lives one level above the app directory.

```sh
./core/build.sh
python3 -B -c 'import core; assert core.active()'
python3 -B -m unittest core.test_policy
```

For a fresh Ubuntu 24.04 arm64 machine, prepare the x86_64 cross tools without system installation first.

```sh
mkdir -p ../.cache/blood/cross
(
  cd ../.cache/blood
  apt-get download qemu-user libc6-amd64-cross libc6-dev-amd64-cross \
    libgcc-13-dev-amd64-cross libgcc-s1-amd64-cross binutils-x86-64-linux-gnu libcapstone4 liburing2
  for deb in *.deb; do dpkg-deb -x "$deb" cross; done
)
./core/build.sh x86_64
```

Both builds check, lint and run the native Blood tests on the build host. Each runs a C smoke test against the target library and generated header, using QEMU Nehalem for cross builds. Keep BLOOD_CPU=generic to avoid requiring AVX2. Output is in `.cache/blood/<arch>/`. The Ubuntu 24.04 cross build requires glibc 2.34 or newer.

## Packaging

Include `core/__init__.py` alongside the server modules in their own parent directory. For an x86_64 staging root set DESTDIR and run the following from the app directory.

```sh
install -Dm755 ../.cache/blood/x86_64/libcuehouse.so "${DESTDIR:?}/usr/local/lib/libcuehouse.so"
```

The adapter checks CUEHOUSE_CORE_LIB first, then the architecture-specific local build or /usr/local/lib/libcuehouse.so. Set the variable to an absolute library path to override discovery, or an empty string to force Python. Restart the process after changing it. Missing libraries, loader errors or incompatible ABI versions select Python. Check `core.active()` inside the running environment.

## ABI 1

Use the generated cuehouse.h. All inputs and outputs are uint64_t except position, duration and the resume result, which are double seconds. Flags are 0 or 1. No allocation or pointer ownership passes to callers.

- cuehouse_abi() returns 1.
- cuehouse_source_key(healthy, attempted, local, language_match, quality_match, ms) gives a lower key to healthy untried rows, then preferred language, local copies, preferred quality and lower latency. A missing preference matches everything. Use cuehouse_playable(key) for failover eligibility. Python order_sources(rows, language="", quality="", failed=()) keeps unhealthy rows for diagnostics. next_source uses the same arguments and returns a row or None. Pass tried IDs in failed and mark library rows with local=True. Equal keys use case-folded source names then input order.
- cuehouse_release_key(height, avc, seeds) orders 1080, 720, 2160, other, then AVC and higher seed count. Python release_order(rows) breaks ties by ID. Supply validated matches with 0 to 2147483647 seeds. The caller retains title and episode matching, verification and transfer decisions.
- cuehouse_progress(position, duration, ended) returns 0 for invalid input, 1 for partial and 2 for a confirmed end within the final second. Python progress returns a record or raises ValueError. cuehouse_resume(position, duration, done) returns zero for completed or invalid history. The host retains persistence.
