sub check(actual, expected, name)
    if actual <> expected then
        print "FAIL ";name;" got "; actual;" expected ";expected
        m.failed = true
    end if
end sub

sub main()
    m.failed = false
    check(origin("192.168.12.5"),"http://192.168.12.5:19250","private IP")
    check(origin(" HTTP://172.16.2.4:19250/ "),"http://172.16.2.4:19250","normalization")
    for each bad in ["", "http://user@host","ftp://server","http://server:0","server:65536","host/a","host?q","host#data","192.168.1.256","10.0.0.2:1234","172.32.0.1","192.168.01.2","8.8.8.8","127.0.0.1"]
        check(origin(bad),"","invalid address " + bad)
    end for
    entry = {id:"0123456789abcdef0123456789abcdef",title:"Night Train",year:"2026",episode:"S02E09",kind:"Series",genres:["Mystery"]}
    following = {id:"abcdef0123456789abcdef0123456789",title:"Night Train",year:"2026",episode:"S02E10",kind:"Series"}
    unrelated = {title:"Night Train",year:"2026",episode:"S03E10",kind:"Series"}
    check(validId(entry.id),true,"library key")
    check(validId("../tv/pair"),false,"invalid key")
    check(nextItem(entry,[entry,unrelated,following]).id,following.id,"exact successor")
    check(nextItem(entry,[unrelated]),invalid,"no cross-season")
    check(nextItem(entry,[following,following]),invalid,"ambiguous successor")
    history = {}
    saved = {}
    saved[entry.id] = true
    history[entry.id] = {position:124.5,duration:2500,done:false}
    check(matches(entry,1,"",history,saved),true,"continue")
    check(matches(entry,2,"",history,saved),false,"movie filter")
    check(matches(entry,3,"",history,saved),true,"series filter")
    check(matches(entry,4,"",history,saved),true,"saved")
    check(matches(following,4,"",history,saved),false,"unsaved")
    check(matches(entry,5,"train s02e09",history,saved),true,"episode search")
    check(resumeAt(history[entry.id]),124,"resume")
    history[entry.id].done = true
    check(resumeAt(history[entry.id]),0,"finished")
    check(stamp(3665),"1:01:05","time")
    check(stamp(59),"0:59","seconds")
    check(mediaPath(entry.id,124.5,"1.25",{index:1},{index:4}),"/tv/play/" + entry.id + "?start=124&speed=1.25&audio=1&subtitle=4","track indexes")
    check(mediaPath(entry.id,0,"1",invalid,invalid),"/tv/play/" + entry.id + "?start=0&speed=1","silent movie")
    expected = [115,120,125,130,140]
    i = 0
    for each rate in ["0.75","1","1.25","1.5","2"]
        check(sourceTime(100,20,rate,2500),expected[i],"source time " + rate)
        i += 1
    end for
    check(sourceTime(100,20,"2",135),135,"duration clamp")
    exerciseScene(entry,following,history,saved)
    exercisePlayer()
    if not m.failed then print "PASS Cuehouse fixtures"
end sub


sub exerciseScene(entry,following,history,saved)
    m.canvas = CreateObject("roSGNode","Group")
    m.sheet = CreateObject("roSGNode","Group")
    m.notice = CreateObject("roSGNode","Group")
    m.white = "0xfaf6eeff"
    m.ink = "0x0c0e12ff"
    m.red = "0xff553dff"
    m.dim = "0xa9aebaff"
    m.tab = 0
    m.cursor = 0
    m.query = ""
    m.prefs = {base:"http://192.168.1.8:19250",speed:1,resume:true,auto:false}
    m.rates = ["0.75","1","1.25","1.5","2"]
    m.home = {library:[],saved:saved,history:history}
    browse()
    check(m.inNav,true,"empty library")
    history[entry.id].done = false
    m.home.library = [entry,following]
    for i = 1 to 5
        m.home.library.Push({id:"0000000000000000000000000000000" + i.ToStr(),title:"Movie " + i.ToStr(),year:"2024",kind:"Movie",episode:"",overview:"A quiet night."})
    end for
    browse()
    check(m.frames.Count(),6,"visible posters")
    onKeyEvent("down",true)
    check(m.cursor,6,"second page")
    onKeyEvent("rewind",true)
    check(m.cursor,0,"first page")
    onKeyEvent("up",true)
    onKeyEvent("right",true)
    onKeyEvent("OK",true)
    check(m.items.Count(),1,"continue via remote")
    m.entry = entry
    m.quick = false
    m.playing = false
    prepare({duration:2500,audio:[{index:0,label:"English"},{index:1,label:"Japanese"}],defaultAudio:1,subtitles:[{index:4,label:"English SDH"}]})
    check(m.sound,1,"default audio")
    check(m.pos,124,"details resume")
    onKeyEvent("down",true)
    onKeyEvent("OK",true)
    check(m.mode,"options","track menu")
    onKeyEvent("right",true)
    onKeyEvent("down",true)
    onKeyEvent("right",true)
    onKeyEvent("down",true)
    onKeyEvent("right",true)
    check(m.speed,2,"speed selection")
    check(m.sound,0,"audio selection")
    check(m.subs[m.sub].index,4,"subtitle selection")
    onKeyEvent("down",true)
    onKeyEvent("OK",true)
    check(m.mode,"details","apply options")
end sub

' Fake only the device-side fields that the test changes.
sub exercisePlayer()
    m.hud = CreateObject("roSGNode","Group")
    m.hud.visible = false
    m.film = {state:"playing",position:20}
    m.fade = {}
    m.seekDelay = {}
    m.watchdog = {}
    m.mode = "player"
    m.playing = true
    m.ready = true
    m.seeking = false
    m.rate = "1.25"
    m.offset = 124
    m.pos = 124
    m.lastSaved = 124
    m.queue = []
    m.writer = {busy:true}
    videoTime()
    check(m.pos,149,"rate applied to elapsed seconds only")
    check(m.queue.Count(),1,"checkpoint queued")
    check(m.queue[0].body.position,149,"source time persisted")
    check(m.queue[0].body.done,false,"unfinished")
    onKeyEvent("left",true)
    onKeyEvent("left",true)
    onKeyEvent("fastforward",true)
    check(m.target,189,"pending seek coalesced")
    m.film.position = 21
    videoTime()
    check(m.pos,149,"ignore stale position during seek")
    m.seeking = false
    onKeyEvent("down",true)
    check(m.film.control,"pause","options pause")
    onKeyEvent("right",true)
    onKeyEvent("back",true)
    check(m.mode,"player","return to player")
    check(m.speed,2,"undo pending speed change")
    check(m.film.control,"resume","resume after options")
    m.film.state = "paused"
    onKeyEvent("down",true)
    onKeyEvent("back",true)
    check(m.film.control,"pause","respect prior pause")
    m.pos = m.info.duration
    checkpoint(true)
    check(m.queue.Peek().body.done,true,"completed checkpoint")
    check(resumeAt(m.home.history[m.entry.id]),0,"finished title clears resume")
end sub
