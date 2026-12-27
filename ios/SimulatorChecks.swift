#if DEBUG && targetEnvironment(simulator)
import Foundation
import AVFoundation

extension Library {
    // Only run against the isolated, synthetic fixture server.
    func runChecks() async {
        guard base.absoluteString=="http://127.0.0.1:19486" else { return }
        let result = URL.documentsDirectory.appendingPathComponent("results.txt")
        var log = ""
        func record(_ s:String) {
            log += s+"\n"
            try? log.write(to:result,atomically:true,encoding:.utf8)
        }
        await refresh()
        while loading { try? await Task.sleep(for:.milliseconds(100)) }
        guard films.count == 2, films.map(\.title).sorted()==["Polar Day","Solstice"] else {
            record("Fixture unavailable"); return
        }
        for film in films {
            if offline.contains(where:{$0.id==film.id}) { remove(film) }
            for mode in ["Server","Offline"] {
                if mode=="Offline" {
                    save(film)
                    await download?.value
                    guard offline.contains(where:{$0.id==film.id}) else {
                        record("Download failed "+(message ?? "")); return
                    }
                }
                UserDefaults.standard.removeObject(forKey:film.id)
                await play(film)
                guard let player=screening?.player else { record(message ?? "No player");return }
                for _ in 0..<100 {
                    if player.currentTime().seconds > 1 { break }
                    try? await Task.sleep(for:.milliseconds(150))
                }
                record(film.name+" "+mode+" "+String(player.currentTime().seconds))
                await player.seek(to:CMTime(seconds:13,preferredTimescale:600))
                try? await Task.sleep(for:.seconds(2))
                record("Seek "+String(player.currentTime().seconds))
                screening=nil
                try? await Task.sleep(for:.seconds(1))
            }
        }
        record("Finished")
    }
}
#endif
