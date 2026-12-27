import AVKit
import SwiftUI

struct CatalogTitle: Decodable, Identifiable {
  enum Key: Decodable {
    case anime(Int)
    case screen(String)
    init(from decoder: Decoder) throws {
      let c = try decoder.singleValueContainer()
      if let number = try? c.decode(Int.self) {
        self = .anime(number)
      } else {
        self = .screen(try c.decode(String.self))
      }
    }
    var value: Any {
      switch self {
      case .anime(let n): return n
      case .screen(let s): return s
      }
    }
  }
  let id: Key
  let title: String
  let aliases: [String]?
  let poster, format, synopsis: String?
  let episodes, aired, year: Int?
  var movie: Bool { format == "MOVIE" }
  var label: String {
    [year.map(String.init), movie ? "Movie" : "Series"].compactMap { $0 }.joined(separator: "  ·  ")
  }
}

extension CatalogTitle.Key: Hashable {}

struct Season: Decodable {
  let season: Int
  let episodes: [Int]
}
struct ChapterInfo: Decodable { let title, still, overview: String? }
struct Options: Decodable {
  struct Stream: Decodable {
    let id: String
    let ok: Bool
    let hls: Bool?
  }
  let rows: [Stream]
  let message: String
}

private final class NoRedirect: NSObject, URLSessionTaskDelegate {
  func urlSession(
    _ session: URLSession, task: URLSessionTask,
    willPerformHTTPRedirection response: HTTPURLResponse,
    newRequest request: URLRequest, completionHandler: @escaping (URLRequest?) -> Void
  ) {
    completionHandler(nil)
  }
}

extension Library {
  func catalog<T: Decodable>(_ route: String, _ body: [String: Any]? = nil) async throws -> T {
    var request = URLRequest(url: base.appendingPathComponent("api/" + route))
    if let body {
      let home: SessionInfo = try await catalog("home")
      request.httpMethod = "POST"
      request.setValue(base.absoluteString, forHTTPHeaderField: "Origin")
      request.setValue(home.token, forHTTPHeaderField: "X-Cuehouse")
      request.setValue("application/json", forHTTPHeaderField: "Content-Type")
      request.httpBody = try JSONSerialization.data(withJSONObject: body)
    }
    let (data, response) = try await client.data(for: request, delegate: NoRedirect())
    guard response.mimeType == "application/json", response.url?.host == base.host else {
      throw URLError(.userAuthenticationRequired)
    }
    guard (response as? HTTPURLResponse)?.statusCode == 200 else {
      throw URLError(.badServerResponse)
    }
    return try JSONDecoder().decode(T.self, from: data)
  }

  func art(_ path: String?, _ title: String) -> Cover {
    let key = path ?? ""
    return Cover(
      title: title, code: key.isEmpty ? title : key, url: base.appendingPathComponent(key),
      session: client)
  }

  func stream(_ title: CatalogTitle, season: Int, episode: Int) async throws {
    let tag = title.movie ? "" : String(format: "S%02dE%02d", season, episode)
    if !title.movie,
      let match = (offline + films).first(where: {
        $0.episode == tag && $0.title.localizedCaseInsensitiveCompare(title.title) == .orderedSame
      })
    {
      await play(match)
      return
    }
    let key = "online-\(title.id.value)-\(season)-\(episode)"
    var params: [String: Any] = [
      "id": title.id.value, "title": title.title, "aliases": title.aliases ?? [],
    ]
    if title.movie {
      params["year"] = title.year
    } else {
      params["season"] = season
      params["episode"] = episode
    }
    let choices: Options = try await catalog("stream_choices", params)
    let film = Film(
      id: key, title: title.title, episode: title.movie ? "" : "S\(season) E\(episode)")
    for row in choices.rows
    where row.ok && row.id.range(of: "^[a-f0-9]{32}$", options: .regularExpression) != nil {
      try Task.checkCancellation()
      let path = row.hls == true ? "hls/\(row.id)/master.m3u8" : "watch/\(row.id)"
      let asset = AVURLAsset(
        url: base.appendingPathComponent(path), options: [AVURLAssetHTTPCookiesKey: cookies])
      guard (try? await asset.load(.isPlayable)) == true else { continue }
      let media = AVPlayerItem(asset: asset)
      let player = AVPlayer(playerItem: media)
      for _ in 0..<300 {
        if media.status != .unknown { break }
        try await Task.sleep(for: .milliseconds(100))
      }
      guard media.status == .readyToPlay else { continue }
      #if DEBUG && targetEnvironment(simulator)
        // A simulator without a working host audio route can stall even when muted.
        if CommandLine.arguments.contains("-SilentVideoQA") {
          player.isMuted = true
          if let group = try? await asset.loadMediaSelectionGroup(for: .audible),
            group.allowsEmptySelection
          {
            media.select(nil, in: group)
          }
          for track in media.tracks where track.assetTrack?.mediaType == .audio {
            track.isEnabled = false
          }
        }
      #endif
      let at = UserDefaults.standard.double(forKey: key)
      if at > 3 && at < media.duration.seconds - 5 {
        await player.seek(to: CMTime(seconds: at, preferredTimescale: 600))
      }
      try Task.checkCancellation()
      screening = Screening(film: film, player: player)
      return
    }
    try Task.checkCancellation()
    message =
      choices.message.isEmpty
      ? "No playable source found. Check Online video in Settings." : choices.message
  }
}
private struct SessionInfo: Decodable { let token: String }

struct CatalogView: View {
  let library: Library
  @Binding var tab: Int
  @State private var query = ""
  @State private var results = [CatalogTitle]()
  @State private var status = ""
  @State private var busy = false
  @State private var account = false
  @State private var editServer = false
  @AppStorage("serverHost") private var serverHost = ""
  @State private var selected: CatalogTitle?
  @FocusState private var editing: Bool
  private var term: String { query.trimmingCharacters(in: .whitespacesAndNewlines) }
  var body: some View {
    NavigationStack {
      ScrollView {
        VStack(alignment: .leading, spacing: 20) {
          HStack {
            Masthead(title: "Search")
            Button {
              account = true
            } label: {
              Image(systemName: "globe").font(.title2).frame(width: 44, height: 44)
            }
            .accessibilityLabel("Website, settings and sign in")
          }
          HStack(spacing: 12) {
            Image(systemName: "magnifyingglass").foregroundStyle(.secondary)
            TextField("Movies, anime and TV shows", text: $query).focused($editing)
              .submitLabel(.search).autocorrectionDisabled().onSubmit { editing = false }
            if busy { ProgressView() }
            if !query.isEmpty {
              Button {
                query = ""
                editing = true
              } label: {
                Image(systemName: "xmark.circle.fill").foregroundStyle(.secondary).frame(
                  width: 44, height: 44)
              }
              .accessibilityLabel("Clear search")
            }
          }.padding(.leading, 16).padding(.trailing, 4).frame(height: 52).background(
            .white.opacity(0.08), in: Capsule())
          if !status.isEmpty {
            Text(status).foregroundStyle(.secondary)
            if !serverHost.isEmpty && (library.signingIn || library.films.isEmpty) {
              Button("Check server address") { editServer = true }
            }
          }
          LazyVGrid(
            columns: [GridItem(.adaptive(minimum: 138), spacing: 14)], alignment: .leading,
            spacing: 22
          ) {
            ForEach(results) { item in
              Button {
                selected = item
              } label: {
                VStack(alignment: .leading, spacing: 6) {
                  library.art(item.poster, item.title).aspectRatio(2 / 3, contentMode: .fit)
                  Text(item.title).font(.headline).lineLimit(2)
                  Text(item.label).font(.caption).foregroundStyle(.secondary)
                }.frame(maxWidth: .infinity, alignment: .leading)
              }.buttonStyle(.plain)
            }
          }
          if results.isEmpty && term.isEmpty {
            ContentUnavailableView(
              "Find something to watch", systemImage: "film.stack",
              description: Text("Search by title or browse your saved videos in Library."))
          }
        }.padding(20)
      }.background(midnight).scrollDismissesKeyboard(.interactively)
        .navigationDestination(item: $selected) { item in
          CatalogDetail(library: library, item: item)
        }
        .confirmationDialog("Reconnect to Cuehouse", isPresented: $editServer) {
          Button("Re-enter address") { serverHost = "" }
        } message: {
          Text(
            "Current server: " + serverHost
              + ". Use the same server to keep downloads and viewing history together.")
        }
        .sheet(isPresented: $account, onDismiss: { Task { await library.refresh() } }) {
          NavigationStack {
            Browse(base: library.base, tab: $tab).toolbar { Button("Done") { account = false } }
          }
        }
        .task(id: term) { await search(term) }
        .onChange(of: tab) { if tab != 1 { editing = false } }
    }
  }
  private func search(_ text: String) async {
    results = []
    status = ""
    busy = false
    guard text.count >= 2 else { return }
    busy = true
    defer { if !Task.isCancelled { busy = false } }
    do {
      try await Task.sleep(for: .milliseconds(350))
      async let anime: [CatalogTitle]? = try? library.catalog("stream_anime", ["query": text])
      async let screen: [CatalogTitle]? = try? library.catalog("screen", ["query": text])
      let (a, b) = await (anime, screen)
      try Task.checkCancellation()
      let rows = (a ?? []) + (b ?? [])
      results = rows.sorted {
        $0.title.lowercased().hasPrefix(text.lowercased())
          && !$1.title.lowercased().hasPrefix(text.lowercased())
      }
      if a == nil || b == nil {
        status = "Catalog unavailable. Check your connection or sign in using the globe."
      } else if results.isEmpty {
        status = "No titles found."
      }
    } catch is CancellationError { return } catch { status = error.localizedDescription }
  }
}

extension CatalogTitle: Hashable {
  static func == (lhs: Self, rhs: Self) -> Bool { lhs.id == rhs.id }
  func hash(into hasher: inout Hasher) { hasher.combine(id) }
}

struct CatalogDetail: View {
  let library: Library
  let item: CatalogTitle
  @State private var seasons = [Season]()
  @State private var season = 1
  @State private var guide = [String: ChapterInfo]()
  @State private var playing: Int?
  @State private var loading = true
  @State private var failed = false
  private var numbers: [Int] {
    if let row = seasons.first(where: { $0.season == season }) { return row.episodes }
    return Array(0..<max(0, min(9999, item.aired ?? item.episodes ?? 0))).map { $0 + 1 }
  }
  var body: some View {
    ScrollView {
      LazyVStack(alignment: .leading, spacing: 16) {
        HStack(alignment: .center, spacing: 18) {
          library.art(item.poster, item.title).frame(width: 114, height: 171)
          VStack(alignment: .leading, spacing: 10) {
            Text(item.label).font(.subheadline).foregroundStyle(sea)
            Text(item.title).font(.title2.bold())
          }
        }
        if let text = item.synopsis {
          Text(text).lineLimit(4).foregroundStyle(.secondary).font(.subheadline)
        }
        if playing != nil {
          HStack {
            ProgressView()
            Text("Checking sources…")
            Spacer()
            Button("Cancel") { playing = nil }
          }
        }
        if item.movie {
          Button("Play movie", systemImage: "play.fill") { playing = 0 }.buttonStyle(
            .borderedProminent
          ).disabled(playing != nil)
        } else {
          HStack {
            Text("Episodes").font(.title2.bold())
            Spacer()
            if seasons.count > 1 {
              Picker("Season", selection: $season) {
                ForEach(seasons, id: \.season) { row in Text("Season \(row.season)").tag(row.season)
                }
              }.disabled(playing != nil)
            }
          }
          if loading {
            ProgressView()
          } else if numbers.isEmpty {
            Text(failed ? "Episode lookup failed." : "No episodes listed.").foregroundStyle(
              .secondary)
          }
          ForEach(numbers, id: \.self) { number in
            let info = guide[String(number)]
            Button {
              playing = number
            } label: {
              HStack(spacing: 12) {
                library.art(info?.still ?? item.poster, item.title).frame(width: 112, height: 68)
                  .overlay {
                    if playing == number {
                      ProgressView().padding(8).background(.ultraThinMaterial, in: Circle())
                    }
                  }
                VStack(alignment: .leading, spacing: 5) {
                  Text("\(number). " + (info?.title ?? "Episode \(number)")).font(.headline)
                    .lineLimit(2)
                  if let overview = info?.overview {
                    Text(overview).foregroundStyle(.secondary).font(.caption).lineLimit(2)
                  }
                }
                Spacer(minLength: 0)
                Image(systemName: "play.fill").foregroundStyle(sea)
              }.contentShape(Rectangle())
            }.buttonStyle(.plain).disabled(playing != nil)
          }
        }
      }.padding(20)
    }.background(midnight).navigationBarTitleDisplayMode(.inline)
      .task {
        defer { loading = false }
        guard !item.movie, case .screen(let id) = item.id else { return }
        do {
          let rows: [Season] = try await library.catalog("seasons", ["id": id])
          if !rows.contains(where: { $0.season == season }) { season = rows.first?.season ?? 1 }
          seasons = rows
        } catch { failed = true }
      }
      .task(id: season) {
        guard !item.movie else { return }
        guide = [:]
        var parameters: [String: Any] = ["id": item.id.value]
        if case .screen = item.id { parameters["season"] = season }
        let data: [String: ChapterInfo]? = try? await library.catalog("episode_guide", parameters)
        if !Task.isCancelled { guide = data ?? [:] }
      }
      .task(id: playing) {
        guard let episode = playing else { return }
        do { try await library.stream(item, season: season, episode: episode) } catch {
          if !Task.isCancelled { library.message = error.localizedDescription }
        }
        if !Task.isCancelled { playing = nil }
      }
  }
}
