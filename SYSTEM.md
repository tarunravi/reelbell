# Cuehouse installation and system design

## Install a private library

Clone this repository on the Linux host. Run the following commands from the repository root using Python 3.11 or newer. Install FFmpeg with ffprobe, libx264, AAC and subtitle fonts first.

```sh
umask 077
export DATA_DIR="$HOME/.local/share/cuehouse"
export MEDIA_ROOT="$HOME/Videos/Cuehouse"
mkdir -p "$DATA_DIR" "$MEDIA_ROOT/movies" "$MEDIA_ROOT/tv"
python3 -B server.py
```

Put a playable file in movies or tv. Open [the loopback site](http://127.0.0.1:19248/) on the same host. In another terminal check `curl -fsS http://127.0.0.1:19248/healthz` and `CUEHOUSE_READ_ONLY=1 python3 cuehouse_cli.py library`. An empty library before the first scan is normal.

For a local library container, set MEDIA_ROOT to an existing directory and run `docker compose up --build`. The compose file exposes only host loopback. Use the host installation for the [Access tunnel](README.md) because that configuration requires a loopback bind inside the server process. Never expose the container port to a LAN or public ingress.

## Connect your agent

Use an MCP client with stdio support. In its MCP configuration add the following entry, replacing the script path with the result of `realpath cuehouse_cli.py`. If the agent runs elsewhere, forward port 19248 over SSH first. No package installation or credentials in the configuration are required.

```json
{
  "mcpServers": {
    "cuehouse": {
      "command": "python3",
      "args": ["/absolute/path/to/cuehouse_cli.py", "mcp"],
      "env": {"CUEHOUSE_READ_ONLY": "1"}
    }
  }
}
```

Restart the client. Ask it to call `cuehouse_library` and report the count. See [agent commands](AGENTS-API.md) for enabling write tools on a trusted client. Anyone with direct port access has write access regardless of the adapter setting.

## Load your own indexes

The repo contains no private index list. Online video requires the [VPN reader setup](README.md#streaming-through-a-vpn). Leave the library server on loopback. Set CUEHOUSE_VPN_SOCKET to the reader socket path before starting Cuehouse. Test the VPN in Settings → Online video.

1. In **Settings → Online video → Add stream**, choose **Streaming index (Stremio)**. Enter a name and your provider's public HTTPS URL ending in `/manifest.json`. Do not include a query or credentials. Repeat for each index, up to six. Verify the status and test a title. These providers receive title IDs.
2. Add your authorized download feeds separately under **Settings → Sources**. Configure the qBittorrent Web UI only for server downloads. It does not provide online streams.
3. For optional book adapters put `book-catalogs.json` in DATA_DIR outside Git and restart. Example shape with deliberately unusable hostnames follows. Each lowercase key is a stable edition prefix and menu label. The HTML adapter expects WordPress search results with entry-title or title-post headings, slug pages and MP3 source tags under /wp-content/uploads/ on explicitly listed media hosts. Arbitrary web pages will not work. LibriVox and Archive metadata remain built in.
4. Optional `sites.json` next to the deployed VPN reader enables landing-page checks only. This list cannot add playable media.

```json
{"fiction":{"host":"books.invalid","media":["audio.invalid"]}}
```

Keep state private and back it up with the service stopped. Restore the same catalog keys to keep saved edition IDs valid. Changing a client build does not transfer the server configuration.

## Components and trust boundaries

```mermaid
flowchart LR
  Browser --> Server
  iPhone --> Access[Private authenticated HTTPS tunnel] --> Server
  Agent --> CLI[MCP stdio adapter] --> Server
  subgraph PrivateHost
    Server[Loopback Python server] --> State[(SQLite and private state)]
    Server --> Media[Read-only media and staging]
    Server --> Worker[FFmpeg and ffprobe]
    Server --> Socket[Unix socket]
  end
  Socket --> VPN[Isolated VPN reader] --> Providers[Configured streaming services]
  Server --> Feeds[Download feeds]
  Server --> Client[qBittorrent Web UI]
  Roku --> Gateway[Optional paired LAN gateway] --> Media
```

Feed polling and qBittorrent use their own network settings. A failed VPN reader blocks online video. It does not disable the local library.

## From request to library

```mermaid
flowchart TD
  Request[Website or authorized agent] --> Match{Exact match?}
  Match -->|No| Pending[Wait for next feed refresh or review]
  Pending --> Match
  Match -->|Yes| Check[Check manifest and duplicates]
  Check --> Client[qBittorrent staging]
  Client --> Verify{File and decode checks pass?}
  Verify -->|No| Error[Show failure and retry options]
  Verify -->|Yes| Library[Playable server library]
```

## Playback and offline files

```mermaid
flowchart TD
  Title --> Local{Device copy?}
  Local -->|Yes| AVKit
  Local -->|No| Server{Server file?}
  Server -->|Yes| Direct[MP4 byte ranges or converted HLS] --> AVKit
  Server -->|No| Lookup[Check configured sources through VPN]
  Lookup --> Relay[Same-origin MP4 or HLS relay] --> AVKit
  Relay --> Browser[Browser player]
  Server -->|Save to phone| Download[Original or converted MP4]
  Download --> Validate[Check duration and playability] --> Device[Device storage]
```

Use **Library** for server movies and offline saves. Native Browse checks matching downloaded episodes and then online candidates. For search and playback tests see [the iPhone guide](ios/README.md). If a source check succeeds but playback stalls, check the client codec, audio route and server segment logs separately. A successful metadata check alone does not establish playback.
