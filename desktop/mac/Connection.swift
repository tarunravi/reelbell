import WebKit

struct Decision: Codable {
    let phase, address, saved, message: String
}

private struct Event: Encodable {
    let action, origin, scheme, host: String
    let port: UInt64
    let saved: String
}

func decide(_ action: String, _ address: String, saved: String) -> Decision {
    let text = address.trimmingCharacters(in: .whitespacesAndNewlines)
    var event = Event(action: action, origin: text, scheme: "", host: "", port: 0, saved: saved)
    if text.utf8.count <= 2048, var u = URLComponents(string: text, encodingInvalidCharacters: false),
       let scheme = u.scheme?.lowercased(), let host = u.host?.lowercased(),
       u.user == nil, u.password == nil, u.query == nil, u.fragment == nil,
       ["", "/"].contains(u.path), !text.contains("%"), !text.dropLast(u.path.count).hasSuffix(":"),
       let port = UInt64(exactly: u.port ?? (scheme == "https" ? 443 : 80)) {
        u.path = ""
        u.scheme = scheme
        u.host = host
        if let origin = u.url?.absoluteString {
            event = Event(action: action, origin: origin, scheme: scheme, host: host, port: port, saved: saved)
        }
    }
    let input = try! JSONEncoder().encode(event)
    var result = Data(count: input.count * 3 + 1024)
    let count = input.withUnsafeBytes { src in
        result.withUnsafeMutableBytes { dst in
            Int(cue_decide(src.bindMemory(to: UInt8.self).baseAddress, src.count,
                           dst.bindMemory(to: UInt8.self).baseAddress, dst.count))
        }
    }
    guard blood_last_trap_code() == 0, count > 0,
          let state = try? JSONDecoder().decode(Decision.self, from: result.prefix(count)) else {
        return Decision(phase: "picker", address: "", saved: saved, message: "Enter a valid server address.")
    }
    return state
}

func permits(_ url: URL?, from base: URL?) -> Bool {
    guard let url, let base, url.user == nil, url.password == nil,
          url.scheme == base.scheme, url.host == base.host else { return false }
    let standard = base.scheme == "https" ? 443 : 80
    return (url.port ?? standard) == (base.port ?? standard)
}

private final class Probe: NSObject, URLSessionTaskDelegate {
    func urlSession(_ session: URLSession, task: URLSessionTask,
                    willPerformHTTPRedirection response: HTTPURLResponse, newRequest request: URLRequest,
                    completionHandler: @escaping (URLRequest?) -> Void) { completionHandler(nil) }
}

@MainActor final class Connection: NSObject, ObservableObject, WKNavigationDelegate {
    @Published var state: Decision
    @Published var address: String
    private var work: Task<Void, Never>?
    private var base: URL?
    private let defaults: UserDefaults
    private let session: URLSession
    private(set) var web: WKWebView?

    init(defaults: UserDefaults = .standard) {
        self.defaults = defaults
        let saved = defaults.string(forKey: "server") ?? ""
        let initial = decide("start", saved, saved: saved)
        state = initial
        address = initial.address
        let config = URLSessionConfiguration.ephemeral
        config.urlCredentialStorage = nil
        config.httpCookieStorage = nil
        config.timeoutIntervalForResource = 6
        session = URLSession(configuration: config, delegate: Probe(), delegateQueue: nil)
        super.init()
        if initial.phase == "checking" { send("connect") }
    }

    func send(_ action: String) {
        work?.cancel()
        let next = decide(action, address, saved: state.saved)
        if next.saved != state.saved {
            if next.saved.isEmpty { defaults.removeObject(forKey: "server") }
            else { defaults.set(next.saved, forKey: "server") }
        }
        state = next
        address = next.address
        web?.navigationDelegate = nil
        web?.stopLoading()
        web = nil
        base = nil
        guard let url = URL(string: next.address) else { return }
        if next.phase == "checking" {
            work = Task {
                let ok = await healthy(url)
                if !Task.isCancelled {
                    send(ok ? (action == "test" ? "tested" : "open") :
                        (action == "test" || action == "connect" && next.saved != next.address ? "failed" : "lost"))
                }
            }
        } else if next.phase == "online" {
            base = url
            let config = WKWebViewConfiguration()
            config.websiteDataStore = .nonPersistent()
            config.mediaTypesRequiringUserActionForPlayback = []
            config.preferences.isElementFullscreenEnabled = true
            let view = WKWebView(frame: .zero, configuration: config)
            view.underPageBackgroundColor = NSColor(srgbRed: 12/255, green: 14/255, blue: 18/255, alpha: 1)
            view.navigationDelegate = self
            view.allowsBackForwardNavigationGestures = true
            web = view
            view.load(URLRequest(url: url))
            work = Task { [weak self] in
                var misses: UInt64 = 0
                while !Task.isCancelled {
                    try? await Task.sleep(for: .seconds(30))
                    guard !Task.isCancelled, let self else { return }
                    misses = cue_misses(misses, await self.healthy(url) ? 1 : 0)
                    if misses >= 2 && !Task.isCancelled { self.send("lost"); return }
                }
            }
        }
    }

    func seek(forward: Bool) {
        guard let view = web else { return }
        let script = """
        (()=>{const v=Array.from(document.querySelectorAll('video')).find(v=>v.getClientRects().length);
        return v && Number.isFinite(v.duration) ? [v.currentTime, v.duration, v.currentSrc] : null})()
        """
        view.evaluateJavaScript(script) { [weak self, weak view] result, _ in
            guard let self, let view, view === self.web, let values = result as? [Any],
                  values.count == 3, let at = values[0] as? Double, let duration = values[1] as? Double,
                  let src = values[2] as? String, at >= 0, at <= duration, duration < 1e12 else { return }
            let target = cue_seek(UInt64(at*1000), UInt64(duration*1000), forward ? 1 : 0)
            view.callAsyncJavaScript(
                "const v=Array.from(document.querySelectorAll('video')).find(v=>v.currentSrc===src); if(v)v.currentTime=target",
                arguments: ["src": src, "target": Double(target)/1000], in: nil, in: .page)
        }
    }

    func play(_ command: String) {
        web?.evaluateJavaScript("(()=>{const v=Array.from(document.querySelectorAll('video')).find(v=>v.getClientRects().length); if(v){\(command)}})()")
    }

    private func healthy(_ url: URL) async -> Bool {
        struct Health: Decodable { let ok: Bool }
        do {
            let (data, response) = try await session.data(from: url.appendingPathComponent("healthz"))
            guard (response as? HTTPURLResponse)?.statusCode == 200,
                  let fields = try JSONSerialization.jsonObject(with: data) as? [String: Any],
                  fields.keys.contains("scanned") else { return false }
            return try JSONDecoder().decode(Health.self, from: data).ok
        } catch { return false }
    }

    func webView(_ view: WKWebView, decidePolicyFor action: WKNavigationAction,
                 decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
        let allowed = action.targetFrame?.isMainFrame == true && permits(action.request.url, from: base)
        guard allowed else { decisionHandler(.cancel); return }
        decisionHandler(action.shouldPerformDownload && action.navigationType == .linkActivated ? .download : .allow)
    }

    func webView(_ view: WKWebView, decidePolicyFor response: WKNavigationResponse,
                 decisionHandler: @escaping (WKNavigationResponsePolicy) -> Void) {
        guard permits(response.response.url, from: base), response.canShowMIMEType,
              let status = (response.response as? HTTPURLResponse)?.statusCode, status < 400 else {
            decisionHandler(.cancel)
            if view === web { send("lost") }
            return
        }
        decisionHandler(.allow)
    }

    func webView(_ view: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!, withError error: Error) {
        if view === web && (error as NSError).code != NSURLErrorCancelled { send("lost") }
    }
    func webView(_ view: WKWebView, didFail navigation: WKNavigation!, withError error: Error) {
        webView(view, didFailProvisionalNavigation: navigation, withError: error)
    }
    func webViewWebContentProcessDidTerminate(_ view: WKWebView) {
        if view === web { send("lost") }
    }
}

extension Connection: WKDownloadDelegate {
    func webView(_ view: WKWebView, navigationAction: WKNavigationAction, didBecome download: WKDownload) {
        download.delegate = self
    }

    func download(_ download: WKDownload, willPerformHTTPRedirection response: HTTPURLResponse,
                  newRequest request: URLRequest, decisionHandler: @escaping (WKDownload.RedirectPolicy) -> Void) {
        decisionHandler(permits(request.url, from: base) ? .allow : .cancel)
    }

    func download(_ download: WKDownload, decideDestinationUsing response: URLResponse,
                  suggestedFilename: String, completionHandler: @escaping (URL?) -> Void) {
        guard permits(response.url, from: base), let window = web?.window else {
            completionHandler(nil)
            return
        }
        let panel = NSSavePanel()
        panel.nameFieldStringValue = (suggestedFilename as NSString).lastPathComponent
        panel.beginSheetModal(for: window) { result in
            completionHandler(result == .OK ? panel.url : nil)
        }
    }
}
