import WebKit

@main struct Check {
    @MainActor static func wait(_ label: String, until condition: () async -> Bool) async {
        for _ in 0..<100 {
            if await condition() { print("PASS", label); return }
            try? await Task.sleep(for: .milliseconds(100))
        }
        fatalError("Timeout: " + label)
    }

    @MainActor static func main() async throws {
        _ = NSApplication.shared
        let url = CommandLine.arguments[1]
        let base = URL(string: url)!
        for invalid in ["file:///tmp", "https://example.org/path", url + "?id=1", url + "#x",
                        "http://localhost:0", "http://user@localhost", "http://localhost.example.org",
                        "http://localhost:65536", "https://", "http://localhost:"] {
            precondition(decide("connect", invalid, saved: "").phase == "picker", invalid)
        }
        precondition(permits(URL(string: url + "/#watch"), from: base))
        for other in ["https://localhost", "http://127.0.0.1:1", "file:///tmp", "javascript:alert(1)"] {
            precondition(!permits(URL(string: other), from: base))
        }
        let id = UUID().uuidString
        let defaults = UserDefaults(suiteName: id)!
        defer { defaults.removePersistentDomain(forName: id) }
        let c = Connection(defaults: defaults)
        precondition(c.state.phase == "picker")
        c.address = url
        c.send("test")
        await wait("probe without saving") { c.state.message.contains("Ready") && c.state.saved.isEmpty }
        c.send("connect")
        await wait("connect") { c.web != nil && defaults.string(forKey: "server") == url }
        let web = c.web!
        let window = NSWindow(contentRect: NSRect(x: 0,y: 0,width: 800,height: 600), styleMask: [.titled], backing: .buffered, defer: false)
        window.contentView = web
        window.orderBack(nil)
        await wait("video ready") {
            (try? await web.evaluateJavaScript("document.querySelector('video').readyState >= 1") as? Bool) == true
        }
        c.play("v.play()")
        await wait("H.264 advancing") {
            (try? await web.evaluateJavaScript("document.querySelector('video').currentTime > .3") as? Bool) == true
        }
        c.play("v.pause()")
        c.seek(forward: true)
        await wait("pause and seek") {
            (try? await web.evaluateJavaScript("document.querySelector('video').paused && document.querySelector('video').currentTime > 10") as? Bool) == true
        }
        web.load(URLRequest(url: URL(string: "http://127.0.0.1:1/")!))
        try await Task.sleep(for: .milliseconds(500))
        precondition(permits(web.url, from: base) && c.state.phase == "online")
        c.webViewWebContentProcessDidTerminate(web)
        precondition(c.state.phase == "offline")
        c.send("connect")
        await wait("reconnect") { c.web != nil }
        c.send("choose")
        let reopened = Connection(defaults: defaults)
        await wait("reopen") { reopened.web != nil }
        reopened.send("forget")
        precondition(defaults.string(forKey: "server") == nil)
        print("PASS navigation, offline, forget")
    }
}
