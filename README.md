# Reelbell

A private, single-household cinema for Linux. Browse movies and series, save a list, resume playback, follow an episode, inspect configured sources and review transfers. The web UI, player and JSON API share one origin. Python's standard library, SQLite and FFmpeg handle the backend. The browser needs no extensions, cloud services or build step.

## Run locally

Use Linux with Python 3.11+, procfs, FFmpeg and ffprobe on PATH. The FFmpeg build needs libx264 and AAC. Run from this directory.

```sh
export MEDIA_ROOT=/media
export DATA_DIR="$PWD/state"
python3 server.py
```

Open **http://localhost:19248**. The library works with every integration unset. Supply read-only `movies/` and `tv/` subdirectories. A folder per film or series gives the best title matches. Standard S01E02 names work across season subfolders. Scans run at startup and about every two minutes. Library → Rescan requests another pass. A file's identifier depends on its relative location, so renaming it starts fresh history.

For remote viewing, forward the service's loopback port over SSH and open the same localhost address.

```sh
ssh -N -L 127.0.0.1:19248:127.0.0.1:19248 your-server
```

**Keep the service private.** Anyone who can connect can read the library and approve transfers. Host, Origin and CSRF checks protect browser requests, but they do not authenticate network clients. Do not expose this port to a shared network or public ingress. No remote analytics or external fonts are loaded.

## Container

```sh
docker build -t reelbell:local .
docker run --rm --name reelbell -p 127.0.0.1:19248:19248 \
  -e HOST=0.0.0.0 -v /media:/media:ro -v reelbell-state:/data \
  --read-only --cap-drop=ALL --security-opt=no-new-privileges reelbell:local
```

The image runs as UID/GID 65532. Allow that identity to read media and secret mounts, and write its private state volume. Use one replica. For pod networking set HOST explicitly, restrict ingress to the private forwarding path, and send `Host: localhost:19248` for HTTP probes. A TCP probe also works. Only the state volume needs writes. Back it up while the service is stopped. It contains a SQLite database with viewing activity, catalog metadata, source references and the transfer ledger, plus cached artwork. Keep this directory private and separate from source control. Set disk and CPU limits appropriate for your server. The artwork cache has no automatic eviction.

## Settings

| Environment | Default or meaning |
|---|---|
| HOST, PORT | 127.0.0.1 and 19248. Allowed HTTP hosts are localhost, 127.0.0.1 and [::1] on the bound port or 19248. |
| MEDIA_ROOT | /media, read-only |
| DATA_DIR | ./state for local Python, /data in the image |
| RADARR_URL, RADARR_API_KEY_FILE | Optional Radarr base URL and path to a read-only API key file |
| SONARR_URL, SONARR_API_KEY_FILE | Optional Sonarr base URL and key file |
| PROWLARR_URL, PROWLARR_API_KEY_FILE | Optional Prowlarr base URL and key file |
| QBIT_URL, QBIT_USERNAME_FILE, QBIT_PASSWORD_FILE | Optional qBittorrent WebUI base URL and two separate credential files |
| QBIT_TRUST_LOOPBACK | Optional. Set to 1 only if the existing WebUI already trusts local callers and shares this host. Requires a literal 127.0.0.1 or [::1] URL. Skips the credential files and checks the client version directly. |
| QBIT_SAVE_PATH | /downloads/downloads/reelbell in the client's filesystem |
| INCOMING_ROOT | /incoming, read-only view of exactly QBIT_SAVE_PATH |

Use trusted HTTP(S) service base URLs including any base prefix, without credentials, query strings or API suffixes. Mount secrets as individual plain text files. Keep credentials out of configuration examples, query strings and browser code. Set up the staging directory separately from the library before enabling transfers. Only qBittorrent writes there. Do not let an automatic importer move or rename its contents.

## What happens

- **Library and playback.** Radarr and Sonarr enrich local folders by matching the final directory name. Services shows catalog availability, monitoring, quality profiles and indexer flags. These connections are read-only. Artwork comes from local poster.jpg or fanart.jpg, the connected media manager, or a generated frame. Supported H.264/AAC MP4 uses HTTP ranges. Other supported containers use fragmented MP4, copying compatible H.264 or transcoding to H.264 and stereo AAC on CPU. Use the seek bar below a stream to reopen it at a time offset. Compatibility mode forces encoding. Two simultaneous streaming workers are allowed. Remux seeks can start near a keyframe. Browser support varies. There is no HDR tone mapping, subtitle selection or multichannel output in compatibility mode.
- **Discover.** Only enabled torrent indexers returned by the configured Prowlarr are searched. Each indexer's Torznab movie and TV feed is checked about every 15 minutes. Failures keep the last good snapshot and retry after 1, 2 and 4 minutes, then wait for Services → Retry. When Prowlarr reports a temporary pause, Services shows the scheduled retry time and polling resumes automatically after the pause. Scheduling is approximate and upstream latency can delay the next check. Follows highlight matching titles in those snapshots above a chosen season and episode threshold. This includes existing matches. It is a rolling list, without push notifications or a historical feed archive. Configure sources in Prowlarr.
- **Approval.** Select Check release to request metadata through the same configured Prowlarr origin. No browser-supplied URL is accepted. Redirects, magnets, archives, links, multi-file releases, unknown extensions, v2/hybrid metadata, alternate paths and mismatched sizes or titles stay out of the client. The conservative v1 policy requires one matching regular MP4 or MKV up to 64 GiB and a complete piece table. Only authorize material you have permission to download. A one-use approval expires after two minutes.
- **Transfer.** Confirmation checks qBittorrent 5, rejects existing hashes, records intent and adds the approved bytes stopped under a unique tag and directory. Before starting, it checks the hash, ownership, location, stopped state, zero progress, full file list, size and priority. A mismatch or lost response leaves a review record and no automatic retry. Inspect the client manually. There are no endpoints to start, stop or delete existing jobs. The client's API cannot make concurrent external edits atomic, so avoid other writers for managed jobs. Use a supported, isolated client and verify its stopped-add behavior with disposable legal media before entrusting it with transfers.
- **Completion.** The verifier checks a completed transfer's single regular file, size, link count, container, H.264 video and AAC audio and decodes it before making it playable in place. Changed files lose eligibility. Verification may take time. Files remain in staging. No library import, cleanup or deletion occurs. Malformed or incompatible media stays held. Metadata validation cannot guarantee harmless content. Run patched decoders with OS isolation, resource limits and restricted network access. qBittorrent handles trackers and peers independently.

## HTTP interface

GET endpoints use opaque media IDs from the home response.

| Path | Result |
|---|---|
| /healthz | Process health and last scan time, independent of upstream availability |
| /api/home | Library, history, saved IDs, follows, feed status, offers, managed jobs, integrations and CSRF token |
| /api/catalog | Redacted Radarr and Sonarr title inventory |
| /api/queue | Read-only qBittorrent job summary |
| /api/probe/{id} | Duration and playback capability |
| /image/{id} | Poster, or add ?wide for a backdrop |
| /play/{id} | Direct MP4 with single byte ranges |
| /stream/{id}?start=0 | Fragmented MP4, add &encode=1 for forced transcoding |

POST JSON to /api/ followed by an action below. Include the exact local HTTP Origin and the home response's token in the X-Reelbell header. Refresh after a process restart.

| Action | JSON fields |
|---|---|
| scan | empty object |
| progress | id, position and duration in seconds, done boolean |
| save | id, saved boolean |
| follow | title, season, after |
| unfollow, retry | id of follow or feed |
| search | query |
| check | id of a server-issued offer |
| confirm | single-use ticket from check |

## Verification

```sh
python3 -B -m unittest -v
node --check static/app.js
# Optional, with Playwright and its Chromium binary installed
node test_browser.cjs
```

The Python tests also need libx265 to generate the HEVC fixture. The tests create synthetic videos, an isolated database and loopback HTTP fixtures. They cover byte ranges, decode and playback, persistence, origin checks, redaction, feed outages, approval, duplicate jobs, stopped-state checks, lost responses and staged verification. The optional Chromium test runs the app on a random loopback port at desktop and phone widths. These checks do not establish compatibility with a particular live installation.

DM Sans and Bodoni Moda are bundled under the SIL Open Font License. See the license texts in static/fonts.
