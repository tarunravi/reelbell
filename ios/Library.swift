import AVFoundation
import SwiftUI
import WebKit

struct Film: Codable, Identifiable {
    let id, title, episode: String
    var name: String { episode.isEmpty ? title : title + " · " + episode }
    var file: URL { Library.directory.appendingPathComponent(id + ".mp4") }
}

struct Probe: Decodable {
    struct Track: Decodable {
        let index: Int
        let language, label: String
    }
    let direct: Bool
    let duration: Double
    let subtitles: [Track]
    var english: Track? {
        subtitles.first { ["eng","en"].contains($0.language) && !$0.label.contains("Signs") && !$0.label.contains("Forced") }
    }
}

struct Screening: Identifiable {
    let id = UUID()
    let film: Film
    let player: AVPlayer
}

@MainActor @Observable final class Library {
    nonisolated static let directory = URL.applicationSupportDirectory.appendingPathComponent("Videos")
    static var configuredURL:URL? {
        guard let host=UserDefaults.standard.string(forKey:"serverHost") else{return nil}
        return URL(string:"https://"+host)
    }
    static var defaultURL:URL {configuredURL ?? URL(string:"https://cuehouse.invalid")!}
    let base: URL
    var films = [Film]()
    var preparing: String?
    var offline = [Film]()
    var screening: Screening?
    var message: String?
    var signingIn = false
    var loading = false
    var saving: String?
    var expected:Int64 = 0
    var received: Int64 = 0
    var saveStage = ""
    var download: Task<Void,Never>?
    let client = URLSession(configuration: .ephemeral)
    private(set) var cookies = [HTTPCookie]()

    init() {
        #if DEBUG && targetEnvironment(simulator)
        if CommandLine.arguments.contains("-OfflineQA") {
            base = URL(string:"http://127.0.0.1:1")!
        } else if CommandLine.arguments.contains("-AudioQA") || CommandLine.arguments.contains("-BrowseQA") {
            base = URL(string:"http://127.0.0.1:19672")!
        } else if CommandLine.arguments.contains("-FixtureQA") {
            base = URL(string:"http://127.0.0.1:19486")!
        } else if CommandLine.arguments.contains("-LocalQA") {
            base = URL(string:"http://127.0.0.1:19248")!
        } else {
            base = Self.defaultURL
        }
        #else
        base = Self.defaultURL
        #endif
        readFiles()
    }

    func readFiles() {
        do {
            var folder = Self.directory
            try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
            var values = URLResourceValues()
            values.isExcludedFromBackup = true
            try folder.setResourceValues(values)
            let files = try FileManager.default.contentsOfDirectory(at: folder, includingPropertiesForKeys: nil)
            offline = files.filter { $0.pathExtension == "json" }.compactMap {
                try? JSONDecoder().decode(Film.self, from: Data(contentsOf: $0))
            }.filter { FileManager.default.fileExists(atPath: $0.file.path) }.sorted { $0.name < $1.name }
        } catch { message = error.localizedDescription }
    }

    func refresh() async {
        guard !loading else { return }
        loading = true
        defer { loading = false }
        cookies = await WKWebsiteDataStore.default().httpCookieStore.allCookies().filter {
            $0.domain == base.host && $0.name == "CF_Authorization"
        }
        client.configuration.httpCookieStorage?.removeCookies(since:.distantPast)
        for cookie in cookies { client.configuration.httpCookieStorage?.setCookie(cookie) }
        do {
            let (data,response) = try await client.data(from: base.appendingPathComponent("api/catalog"))
            guard (response as? HTTPURLResponse)?.statusCode == 200,
                  response.mimeType == "application/json", response.url?.host == base.host else {
                films = []
                signingIn = true
                return
            }
            films = try JSONDecoder().decode([Film].self, from: data).sorted {
                $0.name.localizedStandardCompare($1.name) == .orderedAscending
            }
            signingIn = false
        } catch { if !Task.isCancelled { message = error.localizedDescription } }
    }

    func probe(_ film: Film) async throws -> Probe {
        let (data,response) = try await client.data(from: base.appendingPathComponent("api/probe/"+film.id))
        guard response.mimeType == "application/json" else { throw URLError(.userAuthenticationRequired) }
        return try JSONDecoder().decode(Probe.self, from:data)
    }

    func play(_ film: Film) async {
        guard preparing == nil else { return }
        preparing = film.id
        defer { preparing = nil }
        do {
            let asset: AVURLAsset
            if offline.contains(where: { $0.id == film.id }) {
                asset = AVURLAsset(url:film.file)
            } else {
                let p = try await probe(film)
                var url = base.appendingPathComponent(p.direct ? "play/"+film.id : "phone/"+film.id+"/index.m3u8")
                if !p.direct, let track = p.english {
                    url.append(queryItems:[URLQueryItem(name:"subtitle", value:String(track.index))])
                }
                asset = AVURLAsset(url:url,options:[AVURLAssetHTTPCookiesKey:cookies])
            }
            guard try await asset.load(.isPlayable) else { throw URLError(.cannotDecodeContentData) }
            let player = AVPlayer(playerItem:AVPlayerItem(asset:asset))
            let at = UserDefaults.standard.double(forKey:film.id)
            if at > 3 { await player.seek(to: CMTime(seconds:at,preferredTimescale:600)) }
            try Task.checkCancellation()
            screening = Screening(film:film,player:player)
        } catch { message = "Couldn’t play this video. " + error.localizedDescription }
    }

    func save(_ film: Film) {
        guard saving == nil else { return }
        saving = film.id
        saveStage = "Checking video…"
        expected = 0
        received = 0
        download = Task {
            defer { saving = nil; download = nil }
            do {
                let p = try await probe(film)
                var url = base.appendingPathComponent((p.direct ? "play/" : "stream/")+film.id)
                if !p.direct { url.append(queryItems:[URLQueryItem(name:"portable",value:"1")]) }
                saveStage = p.direct ? "Downloading MP4…" : "Converting to MP4…"
                let meter = Task { @MainActor in
                    while !Task.isCancelled {
                        let tasks = await client.allTasks
                        if let task = tasks.first(where: { $0.originalRequest?.url == url && $0 is URLSessionDownloadTask }),
                           !Task.isCancelled {
                            expected = task.countOfBytesExpectedToReceive
                            received = task.countOfBytesReceived
                        }
                        try? await Task.sleep(for:.milliseconds(150))
                    }
                }
                defer { meter.cancel() }
                let (temp,response) = try await client.download(from:url)
                meter.cancel()
                saveStage = "Verifying video…"
                received = Int64((try? temp.resourceValues(forKeys:[.fileSizeKey]).fileSize) ?? 0)
                expected = received
                guard (response as? HTTPURLResponse)?.statusCode == 200, response.mimeType == "video/mp4",
                      response.url?.host == base.host else { throw URLError(.badServerResponse) }
                let staging = Self.directory.appendingPathComponent(UUID().uuidString+".mp4")
                try FileManager.default.moveItem(at:temp,to:staging)
                defer { try? FileManager.default.removeItem(at:staging) }
                let movie = AVURLAsset(url:staging)
                let duration = try await movie.load(.duration).seconds
                guard try await movie.load(.isPlayable), abs(duration-p.duration)<2 else {
                    throw URLError(.cannotDecodeContentData)
                }
                try Task.checkCancellation()
                try JSONEncoder().encode(film).write(to:film.file.appendingPathExtension("json"),options:.atomic)
                try FileManager.default.moveItem(at:staging,to:film.file)
                readFiles()
            } catch {
                if !Task.isCancelled { message = "Download failed. "+error.localizedDescription }
            }
        }
    }

    func remove(_ film: Film) {
        do {
            try FileManager.default.removeItem(at:film.file)
            try FileManager.default.removeItem(at:film.file.appendingPathExtension("json"))
        } catch { message = error.localizedDescription }
        readFiles()
    }
}
