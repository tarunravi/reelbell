import SwiftUI
import AVFoundation
import WebKit
import MediaPlayer

struct Chapter: Codable, Identifiable {
    let id, title: String
    let size: Int
}
struct Book: Codable, Identifiable {
    let id, title, author: String
    var chapters: [Chapter]?
    var tracks: [Chapter] { chapters ?? [] }
}
struct Mark: Codable, Identifiable {
    var id = UUID()
    let chapter: Int
    let seconds: Double
    let text: String
}
struct Position: Codable {
    var chapter = 0
    var seconds = 0.0
    var notes: [Mark] = []
}
struct BookShelf: Decodable { let saved: [Book]; let token: String; let catalogs:[String]? }

@MainActor @Observable final class Reader {
    var base = Library.defaultURL
    let client = URLSession(configuration:.ephemeral)
    let player = AVPlayer()
    var book: Book?
    var saved = [Book]()
    var catalogs = [String]()
    var offline = [Book]()
    var hits = [Book]()
    var message: String?
    var position = Position()
    var duration = 0.0
    var speed: Float = 1
    var playing = false
    var deadline: Date?
    var lastChapter = false
    var progress = ""
    var job: Task<Void,Never>?
    var fetching = false
    var token = ""
    var cookies = [HTTPCookie]()
    var ended: NSObjectProtocol?
    let root = URL.applicationSupportDirectory.appendingPathComponent("Books")
    var ticker: Any?

    init() {
        var dir = root
        try? FileManager.default.createDirectory(at:dir,withIntermediateDirectories:true)
        var v = URLResourceValues()
        v.isExcludedFromBackup = true
        try? dir.setResourceValues(v)
        scan()
        ticker = player.addPeriodicTimeObserver(forInterval:CMTime(seconds:1,preferredTimescale:600),queue:.main) { [weak self] _ in
            Task { @MainActor in self?.tick() }
        }
        let center = MPRemoteCommandCenter.shared()
        center.playCommand.addTarget { [weak self] _ in Task { @MainActor in self?.resume() }; return .success }
        center.pauseCommand.addTarget { [weak self] _ in Task { @MainActor in self?.pause() }; return .success }
    }
    func scan() {
        offline = ((try? FileManager.default.contentsOfDirectory(at:root,includingPropertiesForKeys:nil)) ?? []).compactMap {
            guard $0.pathExtension=="json",let data=try? Data(contentsOf:$0) else { return nil }
            return try? JSONDecoder().decode(Book.self,from:data)
        }.sorted { $0.title < $1.title }
    }
    func file(_ c:Chapter)->URL { root.appendingPathComponent(c.id+".mp3") }
    func local(_ c:Chapter)->Bool { FileManager.default.fileExists(atPath:file(c).path) }
    func remote(_ b:Book,_ c:Chapter)->URL { base.appendingPathComponent("listen/"+b.id+"/"+c.id+".mp3") }
    func connect(_ url:URL) async {
        base=url
        cookies = await WKWebsiteDataStore.default().httpCookieStore.allCookies().filter {
            $0.domain == url.host && $0.name=="CF_Authorization"
        }
        client.configuration.httpCookieStorage?.removeCookies(since:.distantPast)
        for cookie in cookies { client.configuration.httpCookieStorage?.setCookie(cookie) }
        do {
            let shelf:BookShelf = try await fetch([])
            saved=shelf.saved
            catalogs=shelf.catalogs ?? []
            token=shelf.token
        } catch { if offline.isEmpty { message="Connect to Cuehouse or sign in through Browse." } }
    }
    func fetch<T:Decodable>(_ fields:[URLQueryItem]) async throws -> T {
        let (d,r)=try await client.data(from:base.appendingPathComponent("api/books").appending(queryItems:fields))
        guard r.mimeType=="application/json", (r as? HTTPURLResponse)?.statusCode==200 else { throw URLError(.badServerResponse) }
        return try JSONDecoder().decode(T.self,from:d)
    }
    func search(_ query:String,_ index:String) async {
        fetching=true
        defer { fetching=false }
        do { hits=try await fetch([.init(name:"q",value:query),.init(name:"index",value:index)]) }
        catch { message="Search unavailable. Check the connection and try again." }
    }
    func open(_ row:Book) async {
        pause()
        do {
            var chosen=row
            if row.tracks.isEmpty { chosen=try await fetch([.init(name:"id",value:row.id)]) }
            guard !chosen.tracks.isEmpty else { throw URLError(.badServerResponse) }
            book=chosen
            position=(try? JSONDecoder().decode(Position.self,from:UserDefaults.standard.data(forKey:"book."+row.id) ?? Data())) ?? Position()
            if !chosen.tracks.indices.contains(position.chapter) { position.chapter=0; position.seconds=0 }
            load(position.chapter,position.seconds,false)
        } catch { message="No playable chapters. Try another edition." }
    }
    func save(_ b:Book) async {
        let add = !saved.contains{$0.id==b.id}
        var req=URLRequest(url:base.appendingPathComponent("api/book_save"))
        req.httpMethod="POST"
        req.setValue(base.absoluteString,forHTTPHeaderField:"Origin")
        req.setValue(token,forHTTPHeaderField:"X-Cuehouse")
        req.setValue("application/json",forHTTPHeaderField:"Content-Type")
        req.httpBody=try? JSONSerialization.data(withJSONObject:["id":b.id,"saved":add])
        do {
            let (_,r)=try await client.data(for:req)
            guard (r as? HTTPURLResponse)?.statusCode==200, r.mimeType=="application/json" else { throw URLError(.badServerResponse) }
            if add { saved.append(b) } else { saved.removeAll{$0.id==b.id} }
        } catch { message="Could not update your library. Check your sign-in." }
    }
    func download(_ b:Book) {
        guard job==nil else { return }
        job=Task {
            defer { job=nil; progress=""; scan() }
            do {
                for (i,c) in b.tracks.enumerated() {
                    try Task.checkCancellation()
                    progress="Chapter \(i+1) of \(b.tracks.count)"
                    if local(c) { continue }
                    let (tmp,r)=try await client.download(from:remote(b,c))
                    defer { try? FileManager.default.removeItem(at:tmp) }
                    guard r.mimeType=="audio/mpeg", (r as? HTTPURLResponse)?.statusCode==200,
                          let bytes = try tmp.resourceValues(forKeys:[.fileSizeKey]).fileSize, bytes>0, (c.size==0 || bytes==c.size) else { throw URLError(.badServerResponse) }
                    let dest=file(c)
                    try FileManager.default.moveItem(at:tmp,to:dest)
                    guard (try? await AVURLAsset(url:dest).load(.isPlayable))==true else {
                        try? FileManager.default.removeItem(at:dest)
                        throw URLError(.cannotDecodeContentData)
                    }
                }
                try JSONEncoder().encode(b).write(to:root.appendingPathComponent(b.id+".json"),options:.atomic)
            } catch { if !Task.isCancelled { message="Download interrupted. Retry to keep completed chapters." } }
        }
    }
    func remove(_ b:Book) {
        if book?.id==b.id { pause(); book=nil; player.replaceCurrentItem(with:nil) }
        for c in b.tracks { try? FileManager.default.removeItem(at:file(c)) }
        try? FileManager.default.removeItem(at:root.appendingPathComponent(b.id+".json"))
        scan()
    }
    func persist() {
        if let b=book { UserDefaults.standard.set(try? JSONEncoder().encode(position),forKey:"book."+b.id) }
    }
    func tick() {
        guard let b=book,let item=player.currentItem else { return }
        if item.status == .failed && playing { pause(); message="Chapter unavailable. Retry or choose another chapter." }
        if let deadline,Date()>=deadline { pause(); self.deadline=nil }
        let seconds=player.currentTime().seconds
        if !seconds.isFinite {return}
        if item.duration.seconds.isFinite {duration=item.duration.seconds}
        position.seconds=seconds
        persist()
        MPNowPlayingInfoCenter.default().nowPlayingInfo=[MPMediaItemPropertyTitle:b.tracks[position.chapter].title,
            MPMediaItemPropertyAlbumTitle:b.title,MPNowPlayingInfoPropertyElapsedPlaybackTime:seconds,
            MPMediaItemPropertyPlaybackDuration:duration,MPNowPlayingInfoPropertyPlaybackRate:player.rate]
    }
    func pause() { player.pause(); playing=false; persist() }
    func resume() {
        try? AVAudioSession.sharedInstance().setCategory(.playback,mode:.spokenAudio)
        try? AVAudioSession.sharedInstance().setActive(true)
        player.playImmediately(atRate:speed); playing=true
    }
    func seek(_ time:Double) {
        position.seconds=max(0,min(duration>0 ? duration:time,time))
        player.seek(to:CMTime(seconds:position.seconds,preferredTimescale:600))
        persist()
    }
    func load(_ index:Int,_ time:Double=0,_ play:Bool=true) {
        guard let b=book,b.tracks.indices.contains(index) else { return }
        if let ended { NotificationCenter.default.removeObserver(ended) }
        player.pause(); playing=false; duration=0
        position.chapter=index
        let c=b.tracks[index]
        let asset=local(c) ? AVURLAsset(url:file(c)) : AVURLAsset(url:remote(b,c),options:[AVURLAssetHTTPCookiesKey:cookies])
        let item=AVPlayerItem(asset:asset)
        player.replaceCurrentItem(with:item)
        seek(time)
        Task {
            do {
                let length=try await asset.load(.duration).seconds
                guard player.currentItem===item,length.isFinite,length>0 else{return}
                duration=length
            } catch {
                if player.currentItem===item && item.status == .failed {
                    pause()
                    message="Unable to play this part. Check the connection or try another edition."
                }
            }
        }
        ended=NotificationCenter.default.addObserver(forName:AVPlayerItem.didPlayToEndTimeNotification,object:item,queue:.main){ [weak self] _ in
            Task { @MainActor in
                guard let self,self.player.currentItem===item else { return }
                if index+1<b.tracks.count { self.load(index+1,0,!self.lastChapter) } else { self.pause();self.seek(0) }
                self.lastChapter=false
            }
        }
        if play { resume() }
    }
}

struct BooksView: View {
    @Bindable var reader:Reader
    let library:Library
    @State private var query=""
    @AppStorage("bookIndex") private var index="all"
    @State private var detail=false
    var body:some View {
        NavigationStack {
            ScrollView {
                VStack(alignment:.leading,spacing:24){
                    Masthead(title:"Audiobooks")
                    HStack(spacing:10){
                        Image(systemName:"magnifyingglass").foregroundStyle(.secondary)
                        TextField("Title or author",text:$query).submitLabel(.search).onSubmit {search()}
                        if !query.isEmpty {
                            Button {query="";reader.hits=[]} label:{Image(systemName:"xmark.circle.fill")}
                        }
                        Button(action:search){Image(systemName:"arrow.right.circle.fill").font(.title)}
                            .accessibilityLabel("Search").disabled(query.count<2 || reader.fetching)
                    }.padding(.horizontal,15).frame(height:54).background(.white.opacity(0.08),in:Capsule())
                    HStack {
                        Menu {
                            Picker("Catalog",selection:$index){
                                Text("All catalogs").tag("all")
                                ForEach(reader.catalogs,id:\.self){name in Text(name).tag(name)}
                                Text("LibriVox").tag("librivox")
                                Text("Archive audio").tag("archive")
                            }
                        } label:{
                            Label(["librivox":"LibriVox","archive":"Archive audio"][index] ?? (reader.catalogs.contains(index) ? index : "All catalogs"),systemImage:"slider.horizontal.3")
                                .font(.subheadline.bold())
                        }
                        Spacer()
                        if reader.fetching {ProgressView()}
                    }.padding(.top,-12)
                    if !query.isEmpty {
                        rows(reader.hits)
                    } else {
                        if let b=reader.book ?? reader.saved.first ?? reader.offline.first {
                            Spotlight(book:b,reader:reader){ show(b,play:true) }
                        }
                        BookRail(title:"My audiobooks",books:reader.saved,reader:reader){show($0)}
                        BookRail(title:"On this iPhone",books:reader.offline,reader:reader){show($0)}
                        if reader.saved.isEmpty && reader.offline.isEmpty {
                            ContentUnavailableView("Find your first listen",systemImage:"headphones",description:Text("Search by title or author to build your shelf."))
                        }
                    }
                }.padding(.horizontal,20).padding(.bottom,42)
            }.background(midnight.ignoresSafeArea())
            .toolbar(.hidden,for:.navigationBar)
            #if DEBUG && targetEnvironment(simulator)
            .onChange(of:reader.book?.id,initial:true) { if reader.book != nil && CommandLine.arguments.contains("-OfflineQA"){detail=true} }
            #endif
            .navigationDestination(isPresented:$detail){ BookPlayer(reader:reader) }
            .task { await reader.connect(library.base) }
            .refreshable { await reader.connect(library.base) }
            .alert("Audiobooks",isPresented:Binding(get:{reader.message != nil},set:{if !$0 {reader.message=nil}})){
                Button("OK",role:.cancel){}
            } message:{Text(reader.message ?? "")}
        }
    }
    func show(_ b:Book,play:Bool=false){
        Task {
            if reader.book?.id != b.id {await reader.open(b)}
            guard reader.book?.id==b.id else{return}
            detail=true
            if play {reader.resume()}
        }
    }
    func search() {
        if query.count>=2 { Task { await reader.search(query,reader.catalogs.contains(index) || ["librivox","archive"].contains(index) ? index : "all") } }
    }
    func rows(_ items:[Book])->some DynamicViewContent {
        ForEach(items) { b in
            Button { Task { await reader.open(b); detail=reader.book?.id==b.id } } label:{
                Label {
                    VStack(alignment:.leading,spacing:4) {
                        Text(b.title).font(.headline).foregroundColor(.primary)
                        Text(b.author).font(.caption).foregroundColor(.secondary)
                    }
                } icon:{
                    if reader.saved.contains(where:{$0.id==b.id}) {reader.cover(b).frame(width:56,height:56)}
                    else {Image(systemName:"book.closed")}
                }.frame(maxWidth:.infinity,alignment:.leading)
            }
        }
    }
}

struct BookPlayer: View {
    @Bindable var reader:Reader
    @State private var note=""
    func stamp(_ t:Double)->String { String(format:"%d:%02d",Int(t)/60,Int(t)%60) }
    var body:some View {
        if let b=reader.book {
            List {
                Section {
                    VStack(spacing:12) {
                        reader.cover(b).aspectRatio(1,contentMode:.fit).frame(maxWidth:264)
                            .shadow(color:.black.opacity(0.5),radius:24,y:12).padding(.bottom,10)
                        Text(b.title).font(.title2.bold()).multilineTextAlignment(.center)
                        Text(b.author).foregroundStyle(.secondary)
                        Text("PART \(reader.position.chapter+1)  /  \(b.tracks.count)").font(.caption.bold()).tracking(2).foregroundStyle(sea)
                        if !b.tracks[reader.position.chapter].title.hasPrefix("Part ") {Text(b.tracks[reader.position.chapter].title).lineLimit(2)}
                        Slider(value:Binding(get:{reader.duration>0 ? min(reader.position.seconds,reader.duration) : 0},set:{reader.seek($0)}),in:0...max(1,reader.duration)).disabled(reader.duration==0)
                        HStack { Text(stamp(reader.position.seconds));Spacer();Text(reader.duration>0 ? stamp(reader.duration) : "–:––") }.font(.caption.monospacedDigit())
                        controls
                        HStack {
                            Picker("Speed",selection:$reader.speed) {
                                ForEach([Float(0.75),1,1.25,1.5,1.75,2,2.5],id:\.self){ speed in
                                    Text(String(format:"%g×",speed)).tag(speed)
                                }
                            }.onChange(of:reader.speed){ if reader.playing { reader.resume() } }
                            Spacer()
                            Menu {
                                ForEach([10,20,30,60],id:\.self){ m in
                                    Button("\(m) minutes"){reader.lastChapter=false;reader.deadline=Date().addingTimeInterval(Double(m*60))}
                                }
                                Button("End of chapter"){reader.lastChapter=true;reader.deadline=nil}
                                Button("Off"){reader.deadline=nil;reader.lastChapter=false}
                            } label:{Label(reader.lastChapter ? "Chapter end" : reader.deadline?.formatted(date:.omitted,time:.shortened) ?? "Sleep",systemImage:"moon")}
                        }
                    }.buttonStyle(.borderless).listRowBackground(Color.clear)
                }
                Section {
                    Button(reader.saved.contains{$0.id==b.id} ? "Remove from library":"Add to library"){ Task { await reader.save(b) } }
                    if reader.job != nil {
                        Text(reader.progress+" · Keep the app open")
                        Button("Cancel download"){reader.job?.cancel()}
                    } else if reader.offline.contains(where:{$0.id==b.id}) {
                        Label("Available offline",systemImage:"checkmark.circle.fill")
                    } else { Button("Download to iPhone"){reader.download(b)} }
                }
                Section("Notes and bookmarks") {
                    TextField("Note at "+stamp(reader.position.seconds),text:$note,axis:.vertical)
                    Button(note.isEmpty ? "Bookmark this moment":"Save note"){
                        reader.position.notes.append(Mark(chapter:reader.position.chapter,seconds:reader.position.seconds,text:note))
                        note="";reader.persist()
                    }
                    ForEach(reader.position.notes){ m in
                        Button("Ch. \(m.chapter+1) · "+stamp(m.seconds)+"  "+m.text){ reader.load(m.chapter,m.seconds) }
                    }.onDelete { reader.position.notes.remove(atOffsets:$0);reader.persist() }
                }
                Section("Chapters") {
                    ForEach(Array(b.tracks.enumerated()),id:\.offset){ i,c in
                        Button {reader.load(i)} label:{
                            HStack { Text("\(i+1). "+c.title); Spacer();if reader.local(c){Image(systemName:"arrow.down.circle.fill")} }
                        }.foregroundStyle(i==reader.position.chapter ? Color.mint:Color.primary)
                    }
                }
            }.scrollContentBackground(.hidden)
            .background {
                ZStack {
                    midnight
                    reader.cover(b).blur(radius:60).opacity(0.45)
                    LinearGradient(colors:[.clear,midnight.opacity(0.8),midnight],startPoint:.top,endPoint:.bottom)
                }.ignoresSafeArea()
            }
            .navigationTitle("Now playing").navigationBarTitleDisplayMode(.inline)
            .toolbar(.visible,for:.navigationBar).toolbar(.hidden,for:.tabBar)
        }
    }
    var controls:some View {
        HStack {
            Button {reader.load(reader.position.chapter-1)} label:{Image(systemName:"backward.end.fill")}.disabled(reader.position.chapter==0)
            Spacer()
            Button { reader.seek(reader.position.seconds-15) } label:{Image(systemName:"gobackward.15")}
            Spacer()
            Button { if reader.playing {reader.pause()} else {reader.resume()} } label:{Image(systemName:reader.playing ? "pause.circle.fill":"play.circle.fill").font(.system(size:64))}
            Spacer()
            Button {reader.seek(reader.position.seconds+30)} label:{Image(systemName:"goforward.30")}
            Spacer()
            Button {reader.load(reader.position.chapter+1)} label:{Image(systemName:"forward.end.fill")}.disabled(reader.position.chapter+1 >= (reader.book?.tracks.count ?? 0))
        }.font(.title2).foregroundStyle(.white)
    }
}

#if DEBUG && targetEnvironment(simulator)
extension Reader {
    func checkOffline() async {
        guard let b=offline.first(where:{$0.id=="alice_in_wonderland_librivox"}) else {return}
        await open(b)
        let start=position.seconds
        resume()
        try? await Task.sleep(for:.seconds(4))
        pause()
        let mark=position.notes.contains{$0.text=="QA saved spot"}
        let result="Chapter \(position.chapter+1), note \(mark), start \(start), end \(player.currentTime().seconds)"
        try? result.write(to:URL.documentsDirectory.appendingPathComponent("offline.txt"),atomically:true,encoding:.utf8)
    }
    func check(_ url:URL) async {
        guard url.host=="127.0.0.1" else {return}
        func record(_ result:String) {try? result.write(to:URL.documentsDirectory.appendingPathComponent("listen.txt"),atomically:true,encoding:.utf8)}
        await connect(url)
        await search("Alice in Wonderland","librivox")
        guard let row=hits.first(where:{$0.id=="alice_in_wonderland_librivox"}) else { record("Search failed");return }
        await open(row)
        guard let b=book else {record("Book failed");return}
        load(0)
        for _ in 0..<45 {try? await Task.sleep(for:.seconds(1));if player.currentTime().seconds>1 {break}}
        pause()
        let online=player.currentTime().seconds
        record("Online \(online), downloading \(b.tracks.count)")
        download(b);await job?.value
        guard offline.contains(where:{$0.id==b.id}) else {record("Save failed "+(message ?? ""));return}
        load(1,10)
        try? await Task.sleep(for:.seconds(3))
        pause()
        let local=(player.currentItem?.asset as? AVURLAsset)?.url.isFileURL==true
        position.notes.removeAll{$0.text=="QA saved spot"}
        position.notes.append(Mark(chapter:1,seconds:position.seconds,text:"QA saved spot"))
        persist()
        record("Online \(online), saved \(b.tracks.count), offline file \(local), chapter 2 at \(player.currentTime().seconds)")
    }
}
#endif
