import SwiftUI

let midnight = Color(red:0.033,green:0.043,blue:0.065)
let sea = Color(red:0.39,green:0.91,blue:0.81)

struct Masthead: View {
    let title:String
    var body:some View {
        HStack(spacing:10) {
            Image(systemName:"forward.fill").foregroundStyle(sea).font(.title2)
            Text(title).font(.system(.largeTitle,design:.rounded,weight:.bold)).tracking(-1)
            Spacer()
        }.padding(.top,6)
    }
}

struct Cover:View {
    let title:String
    let code:String
    let url:URL
    let session:URLSession
    var radius:CGFloat = 14
    @State private var image:UIImage?
    private static let memory=NSCache<NSString,UIImage>()
    private var tone:Color {
        let colors:[Color]=[.indigo,.teal,.pink,.purple,.orange,.blue]
        return colors[title.utf8.reduce(0){$0+Int($1)} % colors.count]
    }
    var body:some View {
        Rectangle().fill(LinearGradient(colors:[tone,tone.opacity(0.25),midnight],startPoint:.topLeading,endPoint:.bottomTrailing))
            .overlay {
                if let image { Image(uiImage:image).resizable().scaledToFill() }
                else {
                    ZStack {
                        ForEach(0..<5){i in
                            Ellipse().stroke(.white.opacity(0.23),lineWidth:1)
                                .rotationEffect(.degrees(Double(i)*16)).scaleEffect(1.15)
                        }
                        Text(String(title.prefix(1))).font(.system(.largeTitle,design:.serif,weight:.bold))
                    }
                }
            }
            .clipShape(RoundedRectangle(cornerRadius:radius,style:.continuous))
            .overlay(RoundedRectangle(cornerRadius:radius).stroke(.white.opacity(0.1),lineWidth:0.7))
            .accessibilityHidden(true)
            .task(id:code){
                let key=code as NSString
                image=Self.memory.object(forKey:key)
                if image != nil {return}
                let dir=URL.cachesDirectory.appendingPathComponent("Art",isDirectory:true)
                let file=dir.appendingPathComponent(Data(code.utf8).base64EncodedString().replacingOccurrences(of:"/",with:"_"))
                if let local=UIImage(contentsOfFile:file.path){
                    Self.memory.setObject(local,forKey:key);image=local;return
                }
                guard let (bytes,response)=try? await session.data(from:url),
                      response.url?.host==url.host,response.mimeType?.hasPrefix("image/")==true,
                      let art=UIImage(data:bytes),!Task.isCancelled else{return}
                try? FileManager.default.createDirectory(at:dir,withIntermediateDirectories:true)
                try? bytes.write(to:file,options:.atomic)
                Self.memory.setObject(art,forKey:key)
                withAnimation(.easeOut(duration:0.35)){image=art}
            }
    }
}

extension Reader {
    func cover(_ b:Book)->Cover {
        Cover(title:b.title,code:"book-"+b.id,url:base.appendingPathComponent("api/books").appending(queryItems:[URLQueryItem(name:"cover",value:b.id)]),session:client)
    }
}

extension Library {
    func poster(_ f:Film,wide:Bool=false)->Cover {
        var url=base.appendingPathComponent("image/"+f.id)
        if wide {url.append(queryItems:[URLQueryItem(name:"wide",value:nil)])}
        return Cover(title:f.title,code:(wide ? "wide-":"film-")+f.id,url:url,session:client)
    }
}

struct BookRail:View {
    let title:String
    let books:[Book]
    let reader:Reader
    let select:(Book)->Void
    var body:some View {
        if !books.isEmpty {
            VStack(alignment:.leading,spacing:14) {
                Text(title).font(.title2.bold()).tracking(-0.6)
                ScrollView(.horizontal) {
                    LazyHStack(alignment:.top,spacing:14) {
                        ForEach(books){ b in
                            Button {select(b)} label:{
                                VStack(alignment:.leading,spacing:5) {
                                    reader.cover(b).frame(width:148,height:148).padding(.bottom,5)
                                    Text(b.title).font(.subheadline.bold()).lineLimit(2)
                                    Text(b.author).font(.caption).foregroundStyle(.secondary).lineLimit(1)
                                }.frame(width:148,alignment:.leading)
                            }.buttonStyle(.plain)
                            .contextMenu {
                                if reader.offline.contains(where:{$0.id==b.id}){
                                    Button("Remove from iPhone",role:.destructive){reader.remove(b)}
                                }
                            }
                        }
                    }.scrollTargetLayout()
                }.scrollIndicators(.hidden).scrollTargetBehavior(.viewAligned)
            }
        }
    }
}

struct Spotlight:View {
    let book:Book
    let reader:Reader
    let select:()->Void
    var body:some View {
        Button(action:select) {
            HStack(spacing:18) {
                reader.cover(book).frame(width:118,height:118)
                    .shadow(color:.black.opacity(0.4),radius:14,y:7)
                VStack(alignment:.leading,spacing:7){
                    Label(reader.book?.id==book.id ? "CONTINUE":"LISTEN NOW",systemImage:"waveform")
                        .font(.caption2.bold()).tracking(1.4).foregroundStyle(sea)
                    Text(book.title).font(.system(.title3,design:.rounded,weight:.bold)).lineLimit(3)
                    Text(book.author).font(.caption).foregroundStyle(.secondary).lineLimit(1)
                    Label("Listen",systemImage:"play.fill").font(.subheadline.bold())
                        .padding(.horizontal,16).padding(.vertical,9).background(.white,in:Capsule()).foregroundStyle(.black)
                }.frame(maxWidth:.infinity,alignment:.leading)
            }.padding(18)
            .background {
                reader.cover(book).blur(radius:32).overlay(.black.opacity(0.56))
            }.clipShape(.rect(cornerRadius:24))
            .overlay(RoundedRectangle(cornerRadius:24).stroke(.white.opacity(0.14),lineWidth:1))
        }.buttonStyle(.plain)
    }
}

struct Hero:View {
    let title:String
    let subtitle:String
    let artwork:Cover
    let action:String
    let play:()->Void
    var body:some View {
        ZStack(alignment:.bottomLeading){
            artwork
            LinearGradient(stops:[.init(color:.clear,location:0.23),.init(color:.black.opacity(0.65),location:0.66),.init(color:.black.opacity(0.95),location:1)],startPoint:.top,endPoint:.bottom)
            VStack(alignment:.leading,spacing:10) {
                Text(subtitle.uppercased()).font(.caption.bold()).tracking(1.8).foregroundStyle(sea)
                Text(title).font(.system(.largeTitle,design:.rounded,weight:.bold)).tracking(-1).lineLimit(3).minimumScaleFactor(0.7)
                Button(action:play) {
                    Label(action,systemImage:"play.fill").font(.headline).frame(maxWidth:.infinity)
                        .frame(height:48).background(.white,in:Capsule()).foregroundStyle(.black)
                }.padding(.top,6)
            }.padding(20)
        }.frame(height:356).clipShape(.rect(cornerRadius:24))
    }
}

struct ListeningHero:View {
    let book:Book
    let reader:Reader
    let play:()->Void
    var body:some View {
        VStack(spacing:12) {
            reader.cover(book).frame(width:204,height:204)
                .shadow(color:.black.opacity(0.46),radius:16,y:8)
                .padding(.top,6)
            VStack(spacing:4){
                Text(book.title).font(.system(.title2,design:.rounded,weight:.bold))
                    .multilineTextAlignment(.center).lineLimit(2)
                Text(book.author).font(.subheadline).foregroundStyle(.secondary)
            }
            Button(action:play){
                Label(reader.book?.id==book.id && reader.position.seconds>0 ? "Resume" : "Listen now",systemImage:"play.fill")
                    .font(.headline).frame(maxWidth:.infinity).frame(height:48)
                    .background(.white,in:Capsule()).foregroundStyle(.black)
            }
        }.padding(20)
        .background {
            reader.cover(book).blur(radius:38)
                .overlay(LinearGradient(colors:[.black.opacity(0.24),.black.opacity(0.92)],startPoint:.top,endPoint:.bottom))
        }.clipShape(.rect(cornerRadius:26))
        .overlay(RoundedRectangle(cornerRadius:26).stroke(.white.opacity(0.1)))
    }
}
