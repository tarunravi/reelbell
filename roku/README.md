# Cuehouse for Roku

A native SceneGraph channel for one paired Roku and one active Cuehouse stream. The unsigned developer archive is built locally. It has not been tested on hardware or submitted to Roku.

## Pair with the private gateway

1. Enable the [TV listener](../TV.md) on a trusted, isolated LAN. In the web app open **Settings → Connections** and select **Get pairing code**.
2. On the channel’s first screen press OK. Enter the TV address shown there, for example `http://192.168.1.12:19250`. A bare private IPv4 address also works. The gateway checks the exact IP and port, so DNS names, loopback, proxy URLs and other ports are rejected.
3. Enter the eight digits within five minutes, including any leading zeros. If necessary, get a fresh code. Disconnect an existing TV in the web app before replacing it.

The gateway uses **unencrypted HTTP**. Anyone observing LAN traffic can read the code, device token and video. Keep the listener private. The channel stores the token and preferences in Roku’s app registry. **Disconnect** forgets the local token. **Disconnect TV** in the web app revokes it on the server.

All remote URLs are built from the paired address, fixed routes and validated library IDs. JSON requests use roUrlTransfer. Posters and native Video use an authenticated roHttpAgent. The gateway must serve images and playlists directly with only same-origin segment paths. Do not put a redirector or external HLS source in front of it. Roku handles manifest requests internally and the channel cannot inspect every native redirect or segment request.

## Remote

| Screen | Controls |
| --- | --- |
| Library | Left and Right move between posters. Down advances a page. Rewind and Fast Forward page in either direction. Up or Back focuses the sections. |
| Sections | Left and Right highlight. OK opens a section, Search or Settings. Down returns to the current row. Back exits. |
| Title | Play starts immediately. OK opens details with playback options, My list, start over when resuming, and the next episode when available. |
| Video | Play or OK toggles pause. Up shows elapsed source time. Left, Right and Replay skip 10 seconds. Rewind and Fast Forward skip 60 seconds. Down opens options. Back stops and returns to the library. |
| Options | Up and Down select a row. Left and Right cycle choices. OK on Apply commits. Back cancels. Changing a track or speed opens a new stream at the current source time. |
| Settings | Choose a default speed, resume behavior and autoplay. Refresh reloads server data. Disconnect requires confirmation. |

Speeds are 0.75×, 1×, 1.25×, 1.5× and 2×. Audio starts at the probe default. Subtitles start off. Track choices apply to the current title. The server burns supported text subtitles into video, so Roku caption styling does not apply. Next requires a unique consecutive episode with matching title, year and season. Autoplay is off initially.

Progress is sent every 15 source seconds and on pause, Back, stream failure and completion. Writes are asynchronous. Network failure or abruptly leaving with Home can lose the latest checkpoint. There is no persistent offline queue. If playback fails, retry from the last position, change playback options or reconnect. Reload the library after an uncertain list change to avoid toggling twice.

## Build and verify

From this folder with Node.js, npm, Python 3 and a POSIX shell, run

```sh
npm install --no-save --package-lock=false brighterscript@0.73.10 brs@0.45.0
./package.sh
```

The script runs bsc, executes BrightScript fixtures, validates packaged references and creates `dist/Cuehouse.zip` with the manifest at the root. Only runtime resources are included. The artwork uses Cuehouse’s double-forward mark. The bundled DM Sans fonts are decompressed from the web app’s Latin WOFF2 assets under the included OFL. Verify non-Latin titles on device.

The brs interpreter warns that it cannot emulate Task. Fixtures cover addressing, library pages, focus, search, menus, episode matching, track indexes, timing, seek accumulation and progress using synthetic records and simulated player fields. For the separate gateway tests, run `python3 -B -m unittest -v test_tv` from the parent app directory on Linux with FFmpeg and ffprobe. Those tests use generated media and a temporary loopback server.

### Device verification still required

- Check packaging, logo, font fallback, focus and safe margins at HD and FHD. Confirm keyboard dismissal, leading-zero codes, failed pairing and registry persistence after a cold launch.
- Verify authenticated poster, playlist and segment requests on the intended Roku OS. Confirm native Video renders H.264/AAC, maintains A/V sync across segments, and displays burned subtitles. Test all speeds and nonzero resume with long fixtures.
- Exercise rapid skips, changing tracks, Back, Home, completion and next episode. Interrupt the network and revoke the device during playback. Check retries and re-pairing.

Implementation references include Roku’s [Video node](https://developer.roku.com/dev/docs/video), [HTTP agent access](https://developer.roku.com/dev/docs/ifsgnodehttpagentaccess), [URL transfers](https://developer.roku.com/dev/docs/ifurltransfer), [standard keyboard](https://developer.roku.com/dev/docs/standard-keyboard-dialog) and [registry section](https://developer.roku.com/dev/docs/ifregistrysection).
