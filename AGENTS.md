# Working on Cuehouse

Run commands at this repository root. Start with README.md and SYSTEM.md. Use AGENTS-API.md for the stdio tools.

- Keep deployment data, real index lists, provider addresses, cookies, secrets and machine-specific paths out of the tree and Git history. Use synthetic fixtures and a new temporary DATA_DIR and MEDIA_ROOT for testing.
- Keep the listener private. Preserve Host, Origin, token and path checks. Route remote playback through the VPN reader. Never fall back to the device network for provider media.
- Use Python 3.11+, FFmpeg and ffprobe. Run `python3 -B -m unittest -q` and the Playwright suite in README.md. Build changed iOS code for a simulator. Report which playback formats, seeks and downloads actually ran.
- Run the CLI with CUEHOUSE_READ_ONLY=1 for first connection. Obtain the user's direction before changing sources, requesting transfers or deploying. Avoid enabling writes in unattended agents.
- Server routes live in server.py and cuehouse.py. The browser starts at static/index.html. Native clients are in ios/, desktop/ and roku/.
