# Cuehouse

A private movie and series library with one backend for the web app, command line and MCP. Cuehouse reads user-configured sources directly, monitors requests, checks files, controls its own transfers and plays local video. qBittorrent is the only external service needed for transfers. No indexer manager or separate movie, TV or playback server is required.

## Try it

Use Linux with Python 3.11+, procfs, FFmpeg and ffprobe on PATH. FFmpeg needs libx264 and AAC. Provide read-only movies/ and tv/ folders. The local library works without a download client or feeds.

```sh
export MEDIA_ROOT=/media DATA_DIR="$PWD/state"
python3 -B server.py
```

Open [Cuehouse](http://127.0.0.1:19248/). For another computer, forward the loopback port privately.

```sh
ssh -N -L 127.0.0.1:19248:127.0.0.1:19248 your-server
```

**Keep this service private.** Anyone who can access the port can read the library, change sources or request downloads. Host, Origin and CSRF checks are browser safeguards. There is no user login. Never publish the port on a shared network or via public ingress. Run one replica. Stop it before backing up the entire private data directory. This includes SQLite state, feed URLs and secrets, cached metadata, viewing activity, requests and posters.

## Watch

Select **Play** or **Resume** to open the full-window player. Move the pointer or tap to reveal the controls. Hover or drag along the timeline to preview a local frame, then release to seek. The original frame fits the screen by default. **Playback settings** lets you crop to fill, adjust speed or switch to compatibility mode. The next numbered episode appears when it is in the same season and library. It only starts when selected.

- **Space** or **K** toggles playback. **J** and **L** skip ten seconds backward and forward.
- **M** toggles sound. **F** or a double-click on the picture toggles fullscreen where supported. **Esc** backs out of settings, fullscreen or the player.
- Playback progress is shared across devices. The preview worker reads one frame at a time from the local file and stores no thumbnails. If it is busy, the time remains visible. Seeking in a fragmented stream uses CPU encoding for an accurate start.

## Streaming through a VPN

Open **Settings → Online video** to check the tunnel, play the [MDN flower sample](https://developer.mozilla.org/en-US/docs/Web/HTML/Reference/Elements/video), or add a direct HTTPS MP4 or RSS/Atom feed you have permission to use. The feed needs MP4 enclosures on the same host. Use final URLs without redirects, and choose browser-compatible video with byte ranges. URLs, including any signed query, are kept in private server storage. Remove the source when you no longer need it. Search shows matching videos alongside local results. Online playback never starts a torrent.

**Check sites** tests a private list of landing pages through the VPN. It reads the start of each HTML page without executing scripts, following redirects, signing in or playing media. Results are cached for 60 seconds. Copying an address makes no network request. A browser visiting the address uses its own connection.

To configure this optional list, put `sites.json` next to the deployed VPN reader's `vpn_stream.py`. Keep it outside the repository and readable by the reader. Use a JSON array of up to 20 rows, for example `[["Example", "Anime", "https://example.org/"]]`. Each row contains a display name, either `Anime` or `Movies`, and a public HTTPS page address. The app displays these addresses. Never include private links or credentials. A missing file leaves the directory empty.

The optional VPN reader runs separately from the app. Give it an accepted Unix stream socket as file descriptor 0 in a Linux network namespace with an active VPN and a firewall that blocks direct public egress. Run `python3 -B vpn_stream.py` as a nonroot user once per connection, for example with a systemd socket using `Accept=yes` and a service using `StandardInput=socket`. Keep the socket private to the app and limit concurrent processes. Set `CUEHOUSE_VPN_DEVICE` on the reader to the tunnel interface (default `tun0`). The reader binds both Cloudflare DNS over HTTPS and verified HTTPS requests to that interface. Set `CUEHOUSE_VPN_SOCKET` in the web app to the socket path. An absent reader blocks online streaming. The local library works independently. Existing download feed polling, client traffic and other applications retain their own network settings.

## Search and play

Start typing a title in **Search**. Local matches appear immediately. The optional reader looks up anime through AniList and movies and series through Cinemeta, including their cover art, over the VPN. These services receive search terms. Select a poster to browse episodes. A green dot marks a local copy. The latest aired episode is selected when known. For a series without schedule data you can enter a season and episode. Choose audio and embedded text subtitles before playing a local file or in the player. Image subtitles are unsupported.

**Download** checks the selected episode or movie against your configured sources. Ranked offers favor 1080p, AVC and higher reported seed counts. Cuehouse can try three eligible manifests before submitting one transfer. Choose an individual offer in the expanded list to pin the selection instead. Searching or opening a title never submits a transfer. **Settings** includes the Queue, Sources and Online video controls.

### Optional Mac player

For a site using `/watch/<title-slug>/ep-<number>` pages, put a private `watch.json` beside the reader. Example configuration is `{"name":"Studio","host":"studio.example.org","titlePrefix":"Watch"}`. The reader checks the page title for the series and exact episode. The watch button opens the provider's own player in an isolated Chrome window. Provider servers, languages, ads and permissions remain under the provider's control. A page match cannot establish that playback will work.

Run `browser_tunnel.py` as an unprivileged process inside the VPN namespace, with a private listening Unix socket as stdin at `/run/cuehouse-browser/https.sock`. For hosts that require an account-specific runtime directory, set the socket and the Mac's `CUEHOUSE_PLAYER_SOCKET` to `/run/user/<uid>/cuehouse-https.sock`. Only the SSH account should be able to connect. This optional transport permits public HTTPS on port 443 via the VPN. It does not terminate TLS. Never expose it as a public listener. On the Mac, run `mac_player.py` in the desktop session with `CUEHOUSE_WATCH_HOST` set to the exact configured host and `CUEHOUSE_SSH_HOST` set to your existing noninteractive SSH alias. The companion accepts requests only from the local app on port 19248. It opens a temporary profile through a per-window SSH tunnel and closes the tunnel on exit. No companion is required for local playback.

## Find and request

1. Add your own public HTTPS RSS, Atom or Torznab feeds in **Sources**. Use Test, Refresh, Pause or Replace feed to fix an error. No sources are bundled. Secrets stay on the server after setup. Standard HTTPS on port 443 is required. Cross-site downloads, redirect chains, private addresses and invalid certificates are rejected. A failed poll keeps the last good snapshot and backs off from one minute to about an hour. Successful checks repeat every 15 minutes.
2. Press **/** to search. The library and recent results filter as you type. Submit to search supported upstream feeds. Fixed RSS feeds can only return current entries. Search templates can place `{query}` in the URL. Torznab uses the search endpoint. Two optional JSON video list adapters are available through the API for compatible feeds.
3. **Request** selects a specific release. **Request by title** checks the local library, matches the specified movie or episode, and waits for an exact match. Use a year to disambiguate films. A season and episode identify one episode. The optional quality filter accepts 720p, 1080p or 2160p. Automatic matching prefers 1080p, then 720p, then 2160p, then unknown resolution, and uses seed count within each group. It may inspect up to three matching manifests before submission. No alternate is tried after a submission attempt.
4. A **series request** authorizes missing and future matching episodes from the selected season onward. Only episodes found on the configured feeds can be queued. Each check creates up to three new requests. Series transfers wait while three managed transfers are active. **Follow** is for alerts only. A follow never starts a transfer.
5. **Queue** gives the same request IDs, state, error text and next check that agents see. Cancel stops pending work and leaves existing transfers alone. Requests and transfers survive restarts. Uncertain submissions are held for review. Check the client before attempting another release.

Only request media you have permission to acquire. See [Agent tools](AGENTS-API.md) for CLI commands and MCP setup. Run `python3 cuehouse_cli.py mcp` on a machine with access to the local port. Set `CUEHOUSE_READ_ONLY=1` for inspection only.

## Client and storage

| Variable | Purpose |
| --- | --- |
| HOST, PORT | Defaults to 127.0.0.1 and 19248. Browser requests must use localhost, 127.0.0.1 or [::1]. |
| MEDIA_ROOT | /media, read-only. A folder per film or show and S01E02 filenames work best. |
| DATA_DIR | ./state in Python or /data in the container. Use private persistent storage. |
| QBIT_URL | Trusted qBittorrent WebUI base URL. Requires v5 for file transfers and v5.3 for magnet metadata. |
| QBIT_USERNAME_FILE, QBIT_PASSWORD_FILE | File paths for separate client credentials. Keep them outside the source tree. |
| QBIT_TRUST_LOOPBACK | Set to 1 only for an existing client that already trusts local connections on literal 127.0.0.1 or [::1]. |
| QBIT_SAVE_PATH | Dedicated staging folder inside the client. Defaults to /downloads/downloads/reelbell for compatibility. |
| INCOMING_ROOT | Read-only mirror of exactly that staging folder. Defaults to /incoming. |

Keep ordinary importers away from staging. The client must be able to create folders there. A one-file v1 MP4 or MKV manifest is required. Magnets are reduced to a v1 hash before qBittorrent retrieves metadata. A matching file name and exact size, when supplied, are checked. Only then is the job added stopped in a unique directory. The service checks ownership, path, file list, size, priority and zero progress before starting. Existing jobs are never started, stopped or deleted. External concurrent changes cannot be made atomic with the client API.

Completed files must pass container, stream, size, link and decode checks before becoming playable from staging. Verification allows one H.264 or HEVC video up to 4096×2160, one to eight AAC, AC3, EAC3, Opus or FLAC audio tracks and up to 16 text subtitle tracks. Cuehouse ignores small embedded Matroska subtitle fonts. It never extracts or serves them. Other attachments and data streams are rejected. Retry checks an existing file again after failed verification without submitting a second download. Multi-file packs, archives, unsupported codecs and mismatched names require another release. There is no automatic file moving, renaming, cleanup or replacement of an existing copy. Run patched media decoders with resource limits and OS isolation. The client handles peer traffic independently.

Local files are scanned about every two minutes. Compatible MP4 supports byte ranges. Other library media uses fragmented MP4 with remuxing or CPU transcoding. Two streaming workers can run at once. There is no HDR tone mapping or automatic artwork eviction. A changed relative path starts new history. Existing installations can retain the previous SQLite filename. Reconfigure direct feeds when migrating from an older proxy-based installation.

## Container

```sh
docker build -t cuehouse:local .
docker run --rm --name cuehouse -p 127.0.0.1:19248:19248 \
  -e HOST=0.0.0.0 -v /media:/media:ro -v cuehouse-state:/data \
  --read-only --cap-drop=ALL --security-opt=no-new-privileges cuehouse:local
```

The container runs as UID/GID 65532. Set up the mounts and environment above to enable transfers. A client on a different network namespace needs credentials and a private address reachable from the container.

## API and tests

GET /healthz checks the process and scan timestamp. GET /api/home contains local videos, recent offers, feeds, follow alerts, requests and a session token. GET /api/catalog, /api/requests and /api/queue return local titles, requests and the client queue. POST JSON to /api/ with the action name appended, send the exact local Origin and pass the token as X-Cuehouse.

| Action | Input |
| --- | --- |
| search | query |
| stream_anime, screen | query for catalog metadata |
| episode_page | title and episode |
| seasons | series id from a recent screen lookup |
| picks | title and either year or season and episode |
| download | same fields as picks, submits a single ranked request |
| request | offerId or title with optional kind, year, season, episode and quality |
| retry_request, cancel_request | request id |
| source_add | name, url, kind and optional apiKey |
| source_edit | id and changed settings, including enabled |
| source_test, source_remove, retry | source id |
| follow, unfollow | title, season and after, or follow id for removal |
| scan, save, progress | empty object, id and saved, or id, position, duration and done |

```sh
python3 -B -m unittest -q
node --check static/app.js
# Requires Playwright and its Chromium build
node test_browser.cjs
```

Tests generate synthetic media, use temporary storage and simulate feeds and transfers. They require FFmpeg with libx265 for the HEVC case. The DM Sans and Bodoni Moda fonts are bundled under the SIL Open Font License. See static/fonts for the license texts.
