import SwiftUI
import AVKit
import WebKit

@main struct Cuehouse: App {
    @AppStorage("serverHost") private var host=""
    @State private var input=""
    private var validHost:String? {
        let value=input.trimmingCharacters(in:.whitespacesAndNewlines).lowercased()
        guard let parts=URLComponents(string:value.contains("://") ? value : "https://"+value),
              parts.scheme=="https",parts.user==nil,parts.password==nil,parts.port==nil,
              parts.path.isEmpty || parts.path=="/",parts.query==nil,parts.fragment==nil,
              let name=parts.host,name.count<=253,
              name.range(of:"^([a-z0-9][a-z0-9-]{0,62}[.])+[a-z]{2,63}$",options:.regularExpression) != nil
        else {return nil}
        return name
    }
    private var testing:Bool {
        #if DEBUG && targetEnvironment(simulator)
        return CommandLine.arguments.contains{["-LocalQA","-AudioQA","-OfflineQA","-FixtureQA","-BrowseQA"].contains($0)}
        #else
        return false
        #endif
    }
    var body:some Scene {
        WindowGroup {
            if !host.isEmpty || testing {
                CuehouseTabs()
            } else {
                VStack(alignment:.leading,spacing:22) {
                    Masthead(title:"Cuehouse")
                    Text("Connect your server").font(.title.bold())
                    Text("Enter your private Cuehouse HTTPS address. Sign in through the globe in Browse.").foregroundStyle(.secondary)
                    TextField("watch.example.org",text:$input).keyboardType(.URL)
                        .textInputAutocapitalization(.never).autocorrectionDisabled()
                        .padding().background(.white.opacity(0.09),in:Capsule())
                    Button("Continue"){if let validHost {host=validHost}}
                        .buttonStyle(.borderedProminent).tint(sea).disabled(validHost==nil)
                    Spacer()
                }.padding(24).background(midnight).preferredColorScheme(.dark)
            }
        }
    }
}

struct CuehouseTabs:View {
    @State private var library = Library()
    @State private var audio = Reader()
    @State private var tab = 0
    var body:some View {
            TabView(selection:$tab) {
                Shelf(library:library,reader:audio,local:false,tab:$tab)
                    .tabItem { Label("Library",systemImage:"play.rectangle.on.rectangle") }.tag(0)
                CatalogView(library:library,tab:$tab)
                    .tabItem { Label("Browse",systemImage:"magnifyingglass") }.tag(1)
                BooksView(reader:audio,library:library)
                    .tabItem { Label("Books",systemImage:"headphones") }.tag(3)
                Shelf(library:library,reader:audio,local:true,tab:$tab)
                    .tabItem { Label("Downloads",systemImage:"arrow.down.circle") }.tag(2)
            }
            .tint(Color(red:0.4,green:0.89,blue:0.81))
            .preferredColorScheme(.dark)
            #if DEBUG && targetEnvironment(simulator)
            .task {
                if CommandLine.arguments.contains("-BrowseQA") { tab=1 }
                if CommandLine.arguments.contains("-OfflineQA") { tab=3; await audio.checkOffline() }
                if CommandLine.arguments.contains("-AudioQA") { tab=3; await audio.check(library.base) }
                if CommandLine.arguments.contains("-FixtureQA") {
                    await library.runChecks()
                }
            }
            #endif
            .task(id:tab) {
                if tab==0 {
                    audio.base=library.base
                    await library.refresh()
                    await audio.connect(library.base)
                }
            }
            .onChange(of:library.screening?.id) { if library.screening != nil { audio.pause() } }
            .fullScreenCover(item:$library.screening) { showing in
                Player(showing:showing,onFailure:{ reason in
                    Task { @MainActor in library.screening=nil;library.message="Could not start audio. "+reason }
                }).ignoresSafeArea()
                    .onReceive(NotificationCenter.default.publisher(for:AVPlayerItem.failedToPlayToEndTimeNotification,object:showing.player.currentItem)) { _ in
                        library.screening=nil
                        library.message="Playback stopped. Check the connection and try again."
                    }
                    .overlay(alignment:.topTrailing) {
                        Button { library.screening=nil } label: {
                            Image(systemName:"xmark.circle.fill").font(.title).foregroundStyle(.white).shadow(radius:3).padding()
                        }.accessibilityLabel("Close video")
                    }
                    .onDisappear {
                        let player = showing.player
                        player.pause()
                        let time = player.currentTime().seconds
                        let end = player.currentItem?.duration.seconds ?? 0
                        if time.isFinite { UserDefaults.standard.set(time < end-5 ? time : 0, forKey:showing.film.id) }
                    }
            }
            .alert("Cuehouse",isPresented:Binding(get:{library.message != nil},set:{if !$0 { library.message=nil }})){
                Button("OK",role:.cancel){}
            } message:{Text(library.message ?? "")}
    }
}

struct Shelf: View {
    let library: Library
    let reader: Reader
    let local: Bool
    @State private var detail=false
    @Binding var tab: Int
    @State private var query = ""
    @State private var searching = false
    var body: some View {
        NavigationStack {
            let rows = (local ? library.offline : library.films).filter {
                query.isEmpty || $0.name.localizedCaseInsensitiveContains(query)
            }
            let books = (local ? reader.offline : reader.saved).filter {
                query.isEmpty || $0.title.localizedCaseInsensitiveContains(query) || $0.author.localizedCaseInsensitiveContains(query)
            }
            ScrollView {
              VStack(alignment:.leading,spacing:24) {
                HStack {
                    Masthead(title:local ? "Downloads" : "Cuehouse")
                    Button {
                        withAnimation { searching.toggle();query="" }
                    } label:{
                        Image(systemName:searching ? "xmark" : "magnifyingglass").font(.headline)
                            .frame(width:44,height:44).background(.white.opacity(0.1),in:Circle())
                    }.accessibilityLabel(searching ? "Close search" : "Search library").foregroundStyle(.white)
                }
                if searching {
                    TextField("Titles, episodes and authors",text:$query)
                        .padding(15).background(.white.opacity(0.08),in:Capsule())
                }
                if !local && query.isEmpty {
                    if let film=rows.first {
                        Hero(title:film.title,subtitle:film.episode.isEmpty ? "MOVIE" : film.episode,
                             artwork:library.poster(film,wide:true),action:"Play"){
                            Task { await library.play(film) }
                        }
                    } else if let b=reader.book ?? books.first {
                        ListeningHero(book:b,reader:reader){
                            openBook(b,play:true)
                        }
                    }
                }
                if local && !books.isEmpty {
                    Text("Audiobooks").font(.title2.bold())
                    ForEach(books){b in
                        HStack {
                            Button {openBook(b)} label:{
                                HStack(spacing:14){
                                    reader.cover(b).frame(width:88,height:88)
                                    VStack(alignment:.leading,spacing:6){
                                        Text(b.title).font(.headline).lineLimit(2)
                                        Text(b.author).font(.subheadline).foregroundStyle(.secondary)
                                        Label(ByteCountFormatter.string(fromByteCount:b.tracks.reduce(0){$0+Int64((try? reader.file($1).resourceValues(forKeys:[.fileSizeKey]).fileSize) ?? $1.size)},countStyle:.file),systemImage:"checkmark.circle.fill").font(.caption.bold()).foregroundStyle(sea)
                                    }
                                }.frame(maxWidth:.infinity,alignment:.leading)
                            }.buttonStyle(.plain)
                            Menu {Button("Remove from iPhone",role:.destructive){reader.remove(b)}} label:{
                                Image(systemName:"ellipsis").frame(width:44,height:44)
                            }
                        }
                    }
                }
                if let id=library.saving, let film=library.films.first(where:{$0.id==id}) {
                    Section("Saving to iPhone") {
                        Text(film.name)
                        HStack {
                            if library.expected>0 {
                                ProgressView(value:Double(library.received),total:Double(library.expected))
                            } else { ProgressView() }
                            if library.received > 0 {
                                Text(ByteCountFormatter.string(fromByteCount:library.received,countStyle:.file))
                            } else { Text(library.saveStage).font(.subheadline) }
                            Spacer()
                            Button("Cancel"){library.download?.cancel()}
                        }
                        Text("Keep Cuehouse open until the download finishes.").font(.footnote)
                    }
                }
                if !local && library.signingIn {
                    Button("Open Browse to sign in"){tab=1}
                    Text("Tap the globe to sign in, then return to Library.").foregroundStyle(.secondary)
                } else if rows.isEmpty && books.isEmpty {
                    if library.loading && !local { ProgressView() }
                    else {
                        ContentUnavailableView {
                            Label(query.isEmpty ? (local ? "No downloads yet" : "Your library is empty") : "No matches",systemImage:local ? "arrow.down.circle" : "film")
                        } description:{
                            Text(local ? "Download a video or audiobook for your next trip." : "Browse movies and shows or search for an audiobook.")
                        } actions:{
                            Button("Browse titles"){tab=1}.buttonStyle(.borderedProminent).foregroundStyle(.black)
                        }
                    }
                }
                if !rows.isEmpty {
                    let groups=Dictionary(grouping:rows,by: \.title)
                    if !local {
                        Text("In your library").font(.title2.bold())
                        ScrollView(.horizontal) {
                            LazyHStack(alignment:.top,spacing:14){
                                ForEach(groups.keys.sorted(),id: \.self){title in
                                    if let f=groups[title]?.first {
                                        Button {Task {await library.play(f)}} label:{
                                            VStack(alignment:.leading) {
                                                library.poster(f).frame(width:130,height:186)
                                                Text(title).font(.subheadline.bold()).lineLimit(2)
                                            }.frame(width:130,alignment:.leading)
                                        }.buttonStyle(.plain)
                                    }
                                }
                            }
                        }.scrollIndicators(.hidden)
                    }
                }
                if !local {
                    BookRail(title:"Audiobooks",books:books,reader:reader){openBook($0)}
                    if rows.isEmpty && !books.isEmpty {
                        Button {tab=1} label:{
                            HStack {
                                Label("Explore movies and shows",systemImage:"play.rectangle.on.rectangle")
                                Spacer()
                                Image(systemName:"arrow.up.right")
                            }
                        }.font(.headline).padding(18).background(.white.opacity(0.06),in:.rect(cornerRadius:16))
                    }
                }
                if !rows.isEmpty {
                    Text(local ? "Videos" : "All videos").font(.title2.bold())
                    LazyVStack(spacing:12) {
                        ForEach(rows){film in filmRow(film)}
                    }
                }
              }.padding(.horizontal,20).padding(.bottom,36)
            }
            .background(midnight.ignoresSafeArea())
            .toolbar(.hidden,for:.navigationBar)
            .navigationDestination(isPresented:$detail){BookPlayer(reader:reader)}
            .refreshable { if local { library.readFiles();reader.scan() } else { await library.refresh();await reader.connect(library.base) } }
        }
    }

    private func openBook(_ b:Book,play:Bool=false){
        Task {
            if reader.book?.id != b.id {await reader.open(b)}
            guard reader.book?.id==b.id else{return}
            detail=true
            if play {reader.resume()}
        }
    }

    private func filmRow(_ film:Film) -> some View {
        let saved=library.offline.contains(where:{$0.id==film.id})
        return HStack(spacing:14) {
            Button { Task { await library.play(film) } } label: {
                HStack(spacing:14) {
                    if library.preparing == film.id { ProgressView().frame(width:34) }
                    else { library.poster(film,wide:true).frame(width:98,height:66).overlay(Image(systemName:"play.circle.fill").font(.title2).shadow(radius:4)) }
                    VStack(alignment:.leading,spacing:5) {
                        let at=UserDefaults.standard.double(forKey:film.id)
                        Text(film.name)
                            .font(.headline).foregroundStyle(.primary)
                        Text([at>3 ? "Resume at "+Duration.seconds(at).formatted(.time(pattern:at>=3600 ? .hourMinuteSecond : .minuteSecond)) : "",saved ? "On iPhone" : "On server"].filter{!$0.isEmpty}.joined(separator:" · "))
                            .font(.subheadline).foregroundStyle(.secondary)
                    }
                    Spacer()
                }.contentShape(Rectangle())
            }.buttonStyle(.plain)
            if !saved {
                Button { library.save(film) } label:{
                    Image(systemName:"arrow.down.circle").font(.title2).frame(width:44,height:44)
                }.disabled(library.saving != nil).buttonStyle(.borderless).accessibilityLabel("Download to iPhone")
            }
        }.padding(.vertical,5)
        .contextMenu { if saved { Button("Remove from iPhone",role:.destructive){library.remove(film)} } }
        .overlay(alignment:.trailing) {
            if saved { Menu { Button("Remove from iPhone",role:.destructive){library.remove(film)} } label:{Image(systemName:"ellipsis.circle").frame(width:44,height:44)} }
        }
        .swipeActions {
            if saved { Button("Remove from iPhone",role:.destructive){library.remove(film)} }
        }
    }
}

struct Player: UIViewControllerRepresentable {
    let showing: Screening
    let onFailure:(String)->Void
    func makeUIViewController(context:Context) -> AVPlayerViewController {
        let vc = AVPlayerViewController()
        do {
            let session=AVAudioSession.sharedInstance()
            try session.setCategory(.playback,mode:.moviePlayback)
            try session.setActive(true)
        } catch {
            onFailure(error.localizedDescription)
            return vc
        }
        vc.player = showing.player
        vc.speeds = AVPlaybackSpeed.systemDefaultSpeeds
        showing.player.play()
        return vc
    }
    func updateUIViewController(_ vc:AVPlayerViewController,context:Context) {}
}

struct Browse: UIViewRepresentable {
    let base: URL
    @Binding var tab: Int
    func makeUIView(context:Context) -> WKWebView {
        let config=WKWebViewConfiguration()
        config.allowsInlineMediaPlayback=true
        config.applicationNameForUserAgent="CuehouseNative"
        let view=WKWebView(frame:.zero,configuration:config)
        view.allowsBackForwardNavigationGestures=true
        view.load(URLRequest(url:base))
        return view
    }
    func updateUIView(_ view:WKWebView,context:Context) {
        if tab != 1 { view.pauseAllMediaPlayback() }
    }
}
