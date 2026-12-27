# Cuehouse

A private movie and series library with one backend for the web app, command line and MCP. Cuehouse reads user-configured sources directly, monitors requests, checks files, controls its own transfers and plays local and online video. qBittorrent is the only external service needed for transfers. No indexer manager or separate movie, TV or playback server is required.

**[Install Cuehouse, connect your agent and load private indexes](SYSTEM.md)** · Includes three system diagrams. Bring your own streaming indexes and download feeds.

## Apps and setup

- Open the [web launcher](https://cuehouse.tarunravi.com/) after starting the private server. The public host serves a fixed set of static assets. It does not proxy your library.
- [iPhone](ios/README.md) uses SwiftUI and AVKit for the server library and offline downloads.
- [Mac](desktop/README.md) uses Blood for server and playback decisions with SwiftUI, WebKit and native keyboard controls.
- [Roku](roku/README.md) uses a native SceneGraph player for library files. Install the [developer ZIP](https://cuehouse.tarunravi.com/cuehouse-roku.zip) and enable the [private TV gateway](TV.md) on a trusted LAN. TV pairing and playback use cleartext HTTP.
- Open **Settings → Connections** to test the configured qBittorrent 5 Web UI, check VPN and feed health, or issue a short-lived TV pairing code. Keep the Web UI port separate from the torrent peer port. Change the client endpoint on the server while idle and restart to avoid redirecting an in-flight request.
- The optional [Blood library](core/README.md) ranks streams and releases and validates progress. The server reports the active engine in the `policy` field of `/healthz`. Python provides the fallback. The server, browser and Roku still use Python, JavaScript and BrightScript respectively.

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

### Private remote access

For remote viewing, put the entire hostname behind Cloudflare Access with a single-user allow policy and your chosen identity provider. Require Access JWT validation for that application's audience in the local tunnel connector. Route only the exact hostname to the loopback web port with its original Host, HTTPS forwarding metadata and Access assertion. Deny unmatched routes. Leave the TV and torrent client ports private.

Set `CUEHOUSE_ACCESS_HOST` to that hostname without a scheme, path or port. This setting only works on `127.0.0.1`. The app checks the host, scheme, browser origin and CSRF token. The tunnel is responsible for authenticating the user and verifying the Access signature. Anyone admitted by the policy has full control of this personal instance. Test the root, API and media paths while signed out before using a new configuration.

## Watch

In the library, select **Play** or **Resume** to open the full-window player. Move the pointer or tap to reveal the controls. Hover or drag along the timeline to preview a local frame, then release to seek. The original frame fits the screen by default. **Playback settings** lets you crop to fill, adjust speed or switch to compatibility mode. The next numbered episode appears when it is in the same season and library. It only starts when selected.

- **Playback settings → Quality** lists resolutions for the current audio version. Auto uses adaptive HLS when supported or a checked direct file. Local videos offer Original and smaller encodes down to 360p. Switching keeps your place and pause state.
- **Audio and subtitles** includes available tracks and versions. For online titles without a separate English track, the player looks up the exact movie or episode ID on [TheSubtitleDB](https://github.com/thesubtitledb/subtitledb-stremio) through the VPN. It checks for timed English WebVTT and keeps up to two options in memory. Timing can differ between cuts. Sub versions prefer English when available. Captions printed into the picture cannot be removed. **Add a subtitle file** reads SRT or WebVTT in your browser without uploading it.
- **Space** or **K** toggles playback. **J** and **L** skip ten seconds backward and forward.
- **M** toggles sound. **F** or a double-click on the picture toggles fullscreen where supported. **Esc** backs out of settings, fullscreen or the player.
- Playback progress is shared across devices. The preview worker reads one frame at a time from the local file and stores no thumbnails. If it is busy, the time remains visible. Seeking in a fragmented stream uses CPU encoding for an accurate start.

## Streaming through a VPN

Open **Settings → Online video** to test the VPN with the [MDN flower sample](https://developer.mozilla.org/en-US/docs/Web/HTML/Reference/Elements/video). Use **Add stream** for sources you have permission to play.

- **Direct MP4** and **RSS or Atom** use final HTTPS URLs with working byte ranges. Feed enclosures must point to MP4 files on the feed host. Name single episodes like `Orbit S02E08 Sub` and movies like `Orbit 2024`.
- **Streaming index** accepts a public HTTPS Stremio-compatible address ending in `/manifest.json`. Up to six indexes can supply direct MP4 and on-demand HLS video. Opening a title sends its catalog ID and episode number to compatible indexes. AniList lookups may use the episode guide to match a Kitsu or IMDb ID. Movies can also use a TMDB ID. When needed, Cuehouse cross-checks a film’s TMDB to IMDb mapping with Wikidata and Cinemeta. The app keeps resolved URLs in a short-lived private cache. No account cookies, special request headers, external player pages, torrents or DRM clients are supported by this path.
- The server checks up to 12 candidates, four at a time. It measures the MP4 opening range or HLS master and first variant over the VPN. **Recheck** repeats these checks. Browser playback remains the final test. An error or stall advances to another source at the same position when possible. A library copy takes priority. Opening a title never requests a download.
- HLS uses the [bundled player](static/vendor/NOTICE.md) or native browser support. Playlists and optional WebVTT subtitle files must use the same public HTTPS host. Sub versions prefer English subtitles when offered. Use the player menu to switch tracks. The browser receives local media paths. A missing tunnel, an expired source, unsupported playlist features or a redirect can prevent playback. The library stays available offline.

**Check sites** tests a private list of landing pages through the VPN. It reads the start of each HTML page without executing scripts, following redirects, signing in or playing media. Results are cached for 60 seconds. Copying an address makes no network request. A browser visiting the address uses its own connection.

To configure this optional list, put `sites.json` next to the deployed VPN reader's `vpn_stream.py`. Keep it outside the repository and readable by the reader. Use a JSON array of up to 20 rows, for example `[["Example", "Anime", "https://example.org/"]]`. Each row contains a display name, either `Anime` or `Movies`, and a public HTTPS page address. The app displays these addresses. Never include private links or credentials. A missing file leaves the directory empty.

The optional VPN reader runs separately from the app. Give it an accepted Unix stream socket as file descriptor 0 in a Linux network namespace with an active VPN and a firewall that blocks direct public egress. Run `python3 -B vpn_stream.py` as a nonroot user once per connection, for example with a systemd socket using `Accept=yes` and a service using `StandardInput=socket`. Keep the socket private to the app and limit concurrent processes. Set `CUEHOUSE_VPN_DEVICE` on the reader to the tunnel interface (default `tun0`). The reader binds both Cloudflare DNS over HTTPS and verified HTTPS requests to that interface. Set `CUEHOUSE_VPN_SOCKET` in the web app to the socket path. An absent reader blocks online streaming. The local library works independently. Existing download feed polling, client traffic and other applications retain their own network settings.

## Search and play

**Home** shows anime trending on AniList and movie and series rankings from Cinemeta. Results refresh every 15 minutes and cached lists can remain visible during brief outages. Ranking reflects popularity. Playback availability is checked when you open a title, with one automatic retry when an index returns no working sources. Search combines local results with poster matches from those catalogs. Filter by Anime, TV Shows or Movies. Online search terms, poster requests, episode guides from Ani.zip and rankings travel through the VPN.

Select a poster for the watch page. The left column lists released episodes with a green dot on library copies. Use the number field to jump, the source buttons to switch versions and **Series info** for a full page with cast, synopsis, credits and a selectable episode guide. Movies have a similar **Movie info** page. Cast and portraits come from AniList, Cinemeta and [TVmaze](https://www.tvmaze.com/) when available. **Auto next** advances when an episode ends. **Expand** hides the sidebars. Use the player menu for available audio and text subtitles. Image subtitles are unsupported. Selecting a series in the library opens its information page.

**Save file** saves an existing library copy to your device. **Save MP4** uses the same private VPN relay as the player, with the active direct file or the best available MP4 for that episode. HLS playlists cannot be saved this way. **Download to server** sends a ranked match from your feeds to qBittorrent. If the initial results miss an episode, Cuehouse searches for its exact episode number, including verified absolute and season numbers when available. **Request when available** keeps checking for an exact release. Ranked offers favor 1080p, AVC and higher reported seed counts. Cuehouse can try three eligible manifests before submitting one transfer. Choose an individual offer in the expanded list to pin the selection instead. Searching or opening a title never submits a transfer. **Settings** includes the Queue, Sources and Online video controls.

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
| HOST, PORT | Defaults to 127.0.0.1 and 19248. Browser requests must use cuehouse.localhost, localhost, 127.0.0.1 or [::1]. |
| CUEHOUSE_ACCESS_HOST | Optional exact HTTPS hostname behind an Access-validating loopback tunnel. Disabled by default. |
| CUEHOUSE_TV_HOST | Optional private LAN IPv4 for the paired Roku gateway on 19250. Off by default. Use only on trusted networks. |
| CUEHOUSE_CORE_LIB | Optional path to the architecture-specific Blood shared library. An empty value forces Python. |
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
| connection_status, connection_test | empty object, checks configured server only |
| tv_status, tv_code, tv_revoke | empty object, see [TV pairing](TV.md) |
| search | query |
| stream_anime, screen | query for catalog metadata |
| episode_page | title and episode |
| subtitles | catalog id, plus season and episode for a series |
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

Tests generate synthetic media, use temporary storage and simulate feeds and transfers. They require FFmpeg with libx265 for the HEVC case. The DM Sans and Manrope fonts are bundled under the SIL Open Font License. See static/fonts for the license texts.

## Saved titles and seasons

Select **Add to library** from a catalog title to bookmark it on the server. Removing a saved title keeps downloaded files. **Download all** opens a season checklist. Confirm the episode count to request individual aired episodes. Existing files and active requests are skipped. Large selections are submitted in batches of 100. Keep the page open until the queue appears.

The queue shows skipped release checks and the selected file. The worker checks up to twelve unique candidates before submitting one file. Automatic fallback stops before any uncertain client write. Transfers are limited to three concurrent jobs for season requests. Newly downloaded files appear as a separate playback source after verification. The player prefers that source by default.
