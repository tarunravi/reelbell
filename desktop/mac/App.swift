import SwiftUI
import WebKit

private let coral = Color(red: 1, green: 85/255, blue: 61/255)
private let ink = Color(red: 12/255, green: 14/255, blue: 18/255)

struct Browser: NSViewRepresentable {
    let view: WKWebView
    func makeNSView(context: Context) -> WKWebView { view }
    func updateNSView(_ view: WKWebView, context: Context) {}
}

struct Lobby: View {
    @ObservedObject var connection: Connection
    var body: some View {
        let state = connection.state
        let busy = state.phase == "checking"
        let offline = state.phase == "offline"
        ZStack {
            ink
            RadialGradient(colors: [coral.opacity(0.13), .clear], center: .top, startRadius: 0, endRadius: 620)
            VStack(alignment: .leading, spacing: 20) {
                HStack(spacing: 10) {
                    Image(nsImage: NSImage(contentsOf: Bundle.main.url(forResource: "cue", withExtension: "svg")!)!).resizable().frame(width: 40, height: 40)
                    Text("Cuehouse").font(.system(size: 26, weight: .bold)).tracking(-1)
                }.padding(.bottom, 22)
                Text(offline ? "Server offline" : "Connect to your library")
                    .font(.system(size: 36, weight: .bold)).tracking(-1.3)
                Text(offline ? state.message : "Use the local tunnel on this Mac or enter your own HTTPS server address.")
                    .font(.system(size: 16)).foregroundStyle(.secondary).lineSpacing(4).frame(height: 46, alignment: .topLeading)
                HStack {
                    Image(systemName: "server.rack").foregroundStyle(.secondary)
                    TextField("Server address", text: $connection.address)
                        .textFieldStyle(.plain).font(.system(size: 15, design: .monospaced))
                        .disabled(busy || offline).onSubmit { connection.send("connect") }
                    if busy { ProgressView().controlSize(.small) }
                }.padding(15).background(.white.opacity(0.06), in: RoundedRectangle(cornerRadius: 10))
                    .overlay(RoundedRectangle(cornerRadius: 10).stroke(.white.opacity(0.13)))
                HStack(spacing: 14) {
                    Button { connection.send("connect") } label: {
                        Text(offline ? "Reconnect" : "Open Cuehouse").fontWeight(.semibold)
                            .frame(maxWidth: .infinity).padding(.vertical, 13)
                            .background(coral, in: RoundedRectangle(cornerRadius: 10)).foregroundStyle(ink)
                    }.disabled(busy).opacity(busy ? 0.5 : 1)
                    Button { connection.send(busy || offline ? "choose" : "test") } label: {
                        Text(busy ? "Cancel" : offline ? "Change server" : "Test connection")
                            .frame(width: 144).padding(.vertical, 13)
                            .background(.white.opacity(0.08), in: RoundedRectangle(cornerRadius: 10))
                    }
                }.buttonStyle(.plain).font(.system(size: 15))
                Text(offline || connection.address != state.address ? "" : state.message)
                    .foregroundStyle(.secondary).frame(height: 36, alignment: .topLeading)
                if !state.saved.isEmpty && !busy {
                    Button("Forget saved server") { connection.send("forget") }.buttonStyle(.link).tint(.secondary)
                }
            }.foregroundStyle(Color(red: 1, green: 0.97, blue: 0.93)).frame(width: 440)
        }
    }
}

@main struct Cuehouse: App {
    @StateObject private var connection = Connection()
    var body: some Scene {
        Window("Cuehouse", id: "library") {
            Group {
                if let web = connection.web { Browser(view: web).id(ObjectIdentifier(web)) }
                else { Lobby(connection: connection) }
            }.frame(minWidth: 760, minHeight: 560).preferredColorScheme(.dark)
        }
        .defaultSize(width: 1310, height: 860)
        .commands {
            CommandGroup(replacing: .appSettings) {
                Button("Change Server…") { connection.send("choose") }.keyboardShortcut(",")
            }
            CommandMenu("Library") {
                Button("Reload") { connection.web?.reload() }.keyboardShortcut("r")
                Button("Back") { connection.web?.goBack() }.keyboardShortcut("[")
                Button("Forward") { connection.web?.goForward() }.keyboardShortcut("]")
                Divider()
                Button("Play or Pause") { connection.play("v.paused ? v.play() : v.pause()") }.keyboardShortcut("k")
                Button("Back 10 Seconds") { connection.seek(forward: false) }.keyboardShortcut("j")
                Button("Forward 10 Seconds") { connection.seek(forward: true) }.keyboardShortcut("l")
            }
        }
    }
}
