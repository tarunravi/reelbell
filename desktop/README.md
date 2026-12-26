# Cuehouse for Mac

Open Cuehouse and choose **Test connection** to check your server without saving it. **Open Cuehouse** checks the address and remembers it for next launch. The default is the existing local tunnel at `http://cuehouse.localhost:19248`. Start the tunnel separately. For a remote server, enter an HTTPS origin without credentials, path, query or fragment. The server must accept that host and origin, including on POST requests.

Use **⌘,** to switch servers or forget the saved address. Changing servers closes the current player. Two consecutive missed 30-second checks open the offline screen. Reconnect opens the server home page.

| Shortcut | Action |
| --- | --- |
| ⌘K | Play or pause the visible video |
| ⌘J / ⌘L | Skip back or ahead ten seconds |
| ⌘[ / ⌘] | Back or forward |
| ⌘R | Reload |
| Control ⌘F | Toggle Mac fullscreen |

The website supplies the player, source selection, captions and playback history. WebKit uses a fresh, nonpersistent data store per connection. Page navigation stays on the selected origin. The health check rejects redirects. The server's content security policy governs embedded resources. This client does not run a backend, tunnel or downloader service.

## Build

Use Apple silicon, macOS 15 or later, Xcode command line tools and [Blood 0.0.23](https://github.com/anomalyco/blood/releases/tag/v0.0.23). Keep the compiler with its standard library and add its folder to PATH. Keep the sibling `static/cue.svg` for the window and app icon.

Run `./build.sh` in this folder. It tests and statically links Blood, compiles the Swift bridge and ad hoc signs `.build/Cuehouse.app` for local use. Copy the bundle to Applications. No compiler is required at runtime.

Run `./build.sh test` in a Mac desktop session with Python 3 and FFmpeg with libx264. Alternatively use `./build.sh test /path/to/synthetic.mp4` with a 24-second synthetic H.264 clip to skip FFmpeg. Tests run a temporary loopback fixture with isolated preferences. They check connection policy, playback, seeking, blocked navigation, simulated process loss, reconnect and reopening.

Blood owns server selection, origin policy after URL parsing, preference decisions, heartbeat counting and seek bounds. Swift bridges Foundation URL parsing, networking, UserDefaults, SwiftUI, AppKit and WKWebView. The existing web application remains JavaScript.
