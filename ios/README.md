# Cuehouse for iPhone

Requires iOS 17 or later. Open Cuehouse.xcodeproj in Xcode, set a unique bundle identifier and select your signing team and run the app.

- **Library** lists server files. Tap a row to play using AVKit. Direct MP4 uses byte ranges. Other files use the private server’s HLS endpoint with English text rendered when available.
- **Browse** searches both catalogs in SwiftUI. Choose a season and tap an episode to play through AVKit. The globe opens the website for account sign-in, settings and requests. Return with Done to refresh the session. Google may reject embedded sign-in.
- **Downloads** stores playable MP4s under Application Support, excluded from backup. Keep the app open while saving. A copy must pass the duration and playability checks before it appears. Use the menu to remove only the phone copy. Playback position is local to this iPhone.

Debug simulator launches support `-LocalQA` for the Mac loopback tunnel. `-FixtureQA` runs the online and offline checks against a disposable 24-second Solstice MP4 and Polar Day S01E01 MKV on loopback port 19486. Check the simulator app’s Documents/results.txt for advancing playback and seek positions. These switches are absent from release builds.

**Books** searches LibriVox and Books & Poetry through the Cuehouse server. Add to library saves the edition on the server. Download to iPhone keeps a separate local copy. Keep the app open until all MP3 chapters have been checked. Retrying skips completed chapters. Use the menu in Downloads or long-press an offline cover to remove its files. Notes, bookmarks and playback positions stay on that device. Chapters over 32 MiB exceed the current VPN reader limit.

On a disposable simulator, forward the isolated preview to 127.0.0.1 port 19672. Run with -AudioQA to stream and save Alice in Wonderland, then relaunch with -OfflineQA to test the local copy, position and note with the server address set to an unreachable port. Check Documents/listen.txt and Documents/offline.txt. The online check needs an empty simulator library to measure network playback.

Library combines server video artwork with the saved listening shelf. Books uses Apple catalog artwork when the title and author match. The Cuehouse server sends the title and author through its VPN reader to look up covers. The client caches artwork locally and shows a typographic cover while offline or when artwork is missing. Another edition of the same book may have a different cover.

### Saving video to a phone

Open Library and tap the download arrow for a server video. The app probes the file, then downloads either the original compatible MP4 or a portable MP4 converted by Cuehouse. It checks playability and duration before listing the device copy in Downloads. Keep the app open during the transfer. Downloads play through a local file URL, including after seeking. Removing a phone copy leaves the server original intact.

Opening the globe takes you to the web view. Requesting a release there is a separate server-side action. The iPhone never joins a torrent swarm. An online-only stream does not automatically become a native offline video.

On first run enter the HTTPS hostname of your private server without a path, port or credentials. Use your own authenticated tunnel. The application stores the hostname on the device. Use a separate bundle ID for a different server to keep downloaded files and progress separate.

For a local simulator build, select a simulator in Xcode and set the Debug launch argument `-BrowseQA` to use a private loopback forward on port 19672. The optional `-SilentVideoQA` test argument disables audio tracks on online video for simulators without a usable host audio device. Verify advancing frames and seek recovery, then test with audio on a physical device. Both flags are excluded from Release.
