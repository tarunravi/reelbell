# hls.js 1.7.5

Cuehouse serves the [hls.js browser player](https://github.com/video-dev/hls.js/tree/v1.7.5) from its own origin. The full minified build includes alternate audio and text tracks. Its bundled license and attribution are in [hls-LICENSE](hls-LICENSE). [Apache-2.0.txt](Apache-2.0.txt) contains the full license.

To reproduce these unchanged files on a Debian system, run the following commands from this directory.

```sh
tmp=$(mktemp -d)
(cd "$tmp" && npm pack --registry=https://registry.npmjs.org --ignore-scripts hls.js@1.7.5)
tar -xzf "$tmp/hls.js-1.7.5.tgz" -C "$tmp" package/LICENSE package/dist/hls.min.js
install -m 644 "$tmp/package/dist/hls.min.js" hls.min.js
install -m 644 "$tmp/package/LICENSE" hls-LICENSE
install -m 644 /usr/share/common-licenses/Apache-2.0 Apache-2.0.txt
sha256sum hls.min.js hls-LICENSE Apache-2.0.txt
```

The npm package integrity is `sha512-QeE7+eC4fQ5LoeUbfg86tf6M5Nr9LMPMtRCRN42SsKM7AAKGjNULFFlWfKlNZDtBbFBmwQ8VM/pKIcx7TvNE5g==`.

The installed files have these SHA-256 digests.

```
99a4302fc2142d36c221ab34a88a0804efe1f4670b4420da8e2a712f4f77d85a  hls.min.js
ca8773cf798c7ed997d4dd7c8e23c348699f8d5b7462636694cc14de6cda12db  hls-LICENSE
cfc7749b96f63bd31c3c42b5c471bf756814053e847c10f3eb003417bc523d30  Apache-2.0.txt
```
