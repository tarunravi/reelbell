# Private Roku gateway

Leave `CUEHOUSE_TV_HOST` unset to keep the listener off. To enable it, set that variable to one RFC 1918 IPv4 address assigned to the server in its network namespace. The listener binds only that address on TCP 19250. Invalid addresses and bind failures raise a startup error. Keep the desktop server on loopback. A container must be able to bind the chosen address, and the TV must reach it directly with that exact IP and port in the Host header.

**Use a trusted, isolated LAN.** This is cleartext HTTP. Anyone who can observe the connection can read the pairing code, device token and media. Restrict access to the intended device at the network boundary. Do not forward the port, publish it through a reverse proxy or expose it to guest networks. The listener accepts RFC 1918 and loopback peers, rejects forwarded and browser request headers, emits no CORS grants and suppresses request and exception logs. These checks cannot authenticate a device on their own.

## Pairing and administration

The desktop process calls `app.tv = tv.start(app)` once. Route only authenticated loopback POST actions to `app.tv.action(route, body)`.

- `tv_status` returns `enabled`, `url`, `paired` and `name`.
- `tv_code` replaces any pending code and returns `url`, an eight-digit string `code` and Unix expiry time `expires` in seconds. Enter the exact URL and code on the Roku. Codes expire after five minutes, five failed attempts, a successful pairing or a restart.
- `tv_revoke` clears the device, pending code and active playback. Revoke a lost device. An already delivered or in-flight response may still play.

The TV sends JSON `POST /tv/pair` with `{"code":"<eight digits>","name":"Roku"}`. A successful response contains a random 256-bit `token` and replaces any previous pairing. Only the token's SHA-256 digest and fixed name survive a restart. Disabling the listener preserves pairing. Every other request, including each HLS segment and image, requires `Authorization: Bearer <token>`. Never put the token in a URL or log. The listener limits simultaneous connections to 16 and permits 600 requests and 12 pairing submissions per rolling minute across all clients.

## Media contract

- `GET /tv/home` returns library metadata, library-only history and saved flags. `GET /tv/probe/<id>` returns the desktop player's track and duration fields. `GET /tv/image/<id>` returns the poster.
- `GET /tv/play/<id>?start=60&speed=1.25&audio=0&subtitle=1` returns a VOD playlist. All query fields are optional. Defaults are zero seconds, normal speed, default audio and no subtitles. Use track indices from the probe. Speeds are 0.75, 1, 1.25, 1.5 and 2. One active selection is supported. Changing selection invalidates old segment URLs.
- Report source seconds as `min(duration, start + playerSeconds * speed)`. JSON `POST /tv/progress` takes `id`, `position`, `duration` and boolean `done`. JSON `POST /tv/save` toggles `id` and returns `ok` and `saved`.
- The server generates independent six-second MPEG-TS segments on demand, up to 1080p30 H.264 with stereo AAC when audio exists. One TV encoder shares the desktop playback slots. Three recent segments are cached in memory. Each encode has a 40-second timeout and a 12 MiB output limit. Slow CPUs or long seeks can cause buffering. Text subtitles require FFmpeg with libass and installed fonts. Only extracted WebVTT goes into a temporary file. Embedded fonts and image subtitles are unsupported.

Run `python3 -B -m unittest -v test_tv` from the app directory on Linux with FFmpeg and ffprobe available. Tests use temporary SQLite state, generated media and an ephemeral loopback listener. They do not exercise physical Roku devices or LAN routing.
