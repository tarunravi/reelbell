sub openTitle(entry,quick)
    m.entry = entry
    m.quick = quick
    fetch("probe/" + entry.id)
end sub

sub prepare(info)
    if info.duration <= 0 then
        menu("failed","Duration unavailable",["Try again","Return to library"])
        return
    end if
    m.info = info
    m.nextEntry = nextItem(m.entry,m.home.library)
    m.speed = m.prefs.speed
    m.sound = 0
    m.sub = 0
    m.audio = info.audio
    if m.audio.Count() = 0 then m.audio.Push(invalid)
    for i = 0 to m.audio.Count()-1
        if m.audio[i] <> invalid then
            if m.audio[i].index = info.defaultAudio then m.sound = i
        end if
    end for
    m.subs = [invalid]
    m.subs.Append(info.subtitles)
    m.pos = resumeAt(m.home.history[m.entry.id])
    if not m.prefs.resume or m.pos >= info.duration then m.pos = 0
    if m.quick then
        startVideo()
    else
        details()
    end if
end sub

sub details()
    action = "Play    /    " + stamp(m.info.duration)
    if m.pos > 0 then action = "Resume at " + stamp(m.pos) + "    /    " + stamp(m.info.duration)
    save = "+   My list"
    if isSaved(m.entry.id) then save = "Remove from My list"
    choices = [action,"Playback options",save]
    if m.pos > 0 then choices.Push("Start over")
    if m.nextEntry <> invalid then choices.Push("Next    /    " + m.nextEntry.episode)
    menu("details",m.entry.title + "  " + m.entry.episode,choices)
end sub

sub options(at=0)
    sound = "No audio"
    if m.audio[m.sound] <> invalid then sound = m.audio[m.sound].label
    subtext = "Off"
    if m.subs.Count() = 1 then subtext = "None available"
    if m.sub > 0 then subtext = m.subs[m.sub].label
    choices = ["Speed     " + m.rates[m.speed] + "x","Audio     " + sound,"Subtitles     " + subtext,"Apply"]
    if m.playing and m.nextEntry <> invalid then choices.Push("Next    /    " + m.nextEntry.episode)
    menu("options","Playback options",choices,at)
end sub

sub beginOptions()
    m.before = [m.speed,m.sound,m.sub]
    if m.playing then
        m.wasPaused = m.film.state = "paused"
        if m.seeking then return
        m.hud.visible = false
        m.film.control = "pause"
    end if
    options()
end sub

sub closeOptions()
    clear(m.sheet)
    m.speed = m.before[0]
    m.sound = m.before[1]
    m.sub = m.before[2]
    if m.playing then
        m.mode = "player"
        if m.wasPaused then
            showHud("Paused")
        else
            m.film.control = "resume"
            showHud("Playing")
        end if
    else
        details()
    end if
end sub

sub playNext()
    if m.playing then
        checkpoint(false)
        stopVideo()
    end if
    openTitle(m.nextEntry,true)
end sub

sub playbackChoice(i,delta)
    if m.mode = "details" then
        if i = 0 then
            startVideo()
        else if i = 1 then
            beginOptions()
        else if i = 2 then
            fetch("save",{id:m.entry.id})
        else if i = 3 and m.pos > 0 then
            m.pos = 0
            startVideo()
        else
            playNext()
        end if
    else if m.mode = "options" then
        if i < 3 then
            if i = 0 then m.speed = (m.speed+delta+5) mod 5
            if i = 1 then m.sound = (m.sound+delta+m.audio.Count()) mod m.audio.Count()
            if i = 2 then m.sub = (m.sub+delta+m.subs.Count()) mod m.subs.Count()
            options(i)
        else if i = 4 then
            playNext()
        else if m.playing then
            if m.before[0] = m.speed and m.before[1] = m.sound and m.before[2] = m.sub then
                clear(m.sheet)
                closeOptions()
            else
                stopVideo()
                startVideo()
            end if
        else
            details()
        end if
    else if m.mode = "broken" then
        if i = 0 then
            startVideo()
        else if i = 1 then
            details()
        else
            fetch("home")
        end if
    else if m.mode = "ended"
        if m.choices[i] = "Replay" then
            m.pos = 0
            startVideo()
        else if m.choices[i] = "Library"
            browse()
        else
            playNext()
        end if
    end if
end sub

sub startVideo()
    clear(m.sheet)
    m.canvas.visible = false
    m.mode = "player"
    m.playing = true
    m.seeking = false
    m.ready = false
    m.lastSaved = m.pos
    m.offset = Int(m.pos)
    if m.offset >= m.info.duration then m.offset = 0
    m.pos = m.offset
    m.rate = m.rates[m.speed]
    content = CreateObject("roSGNode","ContentNode")
    content.title = m.entry.title
    content.streamFormat = "hls"
    content.url = m.prefs.base + mediaPath(m.entry.id,m.offset,m.rate,m.audio[m.sound],m.subs[m.sub])
    m.film.setHttpAgent(m.agent)
    m.film.content = content
    m.film.visible = true
    m.film.observeField("state","videoState")
    m.film.observeField("position","videoTime")
    m.film.control = "play"
    showHud("Starting…")
    m.watchdog.control = "start"
end sub

sub stopVideo()
    m.playing = false
    m.watchdog.control = "stop"
    m.seekDelay.control = "stop"
    m.fade.control = "stop"
    m.film.unobserveField("state")
    m.film.unobserveField("position")
    m.film.control = "stop"
    m.film.content = invalid
    m.film.visible = false
    m.canvas.visible = true
    m.hud.visible = false
end sub

sub checkpoint(done)
    if not m.ready and not done then return
    rec = {id:m.entry.id,position:m.pos,duration:m.info.duration,done:done}
    m.home.history[m.entry.id] = rec
    m.lastSaved = m.pos
    enqueue("progress",rec)
end sub

sub videoTime()
    if not m.playing or not m.ready or m.seeking then return
    elapsed = m.film.position
    if elapsed < 0 then return
    m.pos = sourceTime(m.offset,elapsed,m.rate,m.info.duration)
    if Abs(m.lastSaved-m.pos) >= 15 then checkpoint(false)
    if m.hud.visible then updateTime()
end sub

sub videoState()
    if not m.playing or m.seeking then return
    state = m.film.state
    if state = "playing" then
        m.watchdog.control = "stop"
        m.ready = true
        if m.mode = "player" then showHud("Playing")
    else if state = "paused" then
        m.watchdog.control = "stop"
        checkpoint(false)
        if m.mode = "player" then showHud("Paused")
    else if state = "buffering"
        m.watchdog.control = "start"
        if m.mode = "player" then showHud("Buffering…")
    else if state = "finished"
        m.pos = m.info.duration
        checkpoint(true)
        stopVideo()
        if m.nextEntry <> invalid and m.prefs.auto then
            playNext()
        else
            choices = ["Replay","Library"]
            if m.nextEntry <> invalid then choices.Unshift("Next    /    " + m.nextEntry.episode)
            menu("ended","Finished",choices)
        end if
    else if state = "error" or state = "stopped"
        streamFailed()
    end if
end sub

sub streamFailed()
    if not m.playing then return
    checkpoint(false)
    stopVideo()
    menu("broken","Playback interrupted",["Retry at " + stamp(m.pos),"Review playback options","Reconnect to server"])
end sub

sub updateTime()
    value = m.pos
    if m.seeking then value = m.target
    m.fill.width = 1136*value/m.info.duration
    m.clock.text = stamp(value) + "   /   " + stamp(m.info.duration)
end sub

sub showHud(status)
    clear(m.hud)
    m.hud.visible = true
    panel(m.hud,0,492,1280,228,"0x0c0e12eb")
    label(m.hud,72,516,780,48,m.entry.title + "    " + m.entry.episode,30,m.white,true)
    m.clock = label(m.hud,858,516,350,48,"",23,m.white)
    m.clock.horizAlign = "right"
    panel(m.hud,72,578,1136,6,"0x434750ff")
    m.fill = panel(m.hud,72,578,1,6,m.red)
    updateTime()
    label(m.hud,72,601,380,48,status + "     " + m.rate + "x",22,m.white,true)
    keys = label(m.hud,460,601,748,48,"OK   Play / Pause     Left / Right   10s     Down   Options",20,m.dim)
    keys.horizAlign = "right"
    m.fade.control = "start"
end sub

sub hideHud()
    if m.film.state = "playing" and not m.seeking then m.hud.visible = false
end sub

sub commitSeek()
    if not m.playing or not m.seeking then return
    stopVideo()
    m.pos = m.target
    startVideo()
end sub

sub playerKey(key)
    if key = "back" then
        checkpoint(false)
        stopVideo()
        browse()
        return
    end if
    if not m.ready then return
    if key = "left" or key = "right" or key = "replay" or key = "rewind" or key = "fastforward" then
        delta = 10
        if key = "left" or key = "replay" then delta = -10
        if key = "rewind" then delta = -60
        if key = "fastforward" then delta = 60
        if not m.seeking then m.target = m.pos
        m.seeking = true
        m.target += delta
        if m.target >= m.info.duration then m.target = Int(m.info.duration)-1
        if m.target < 0 then m.target = 0
        showHud("Seek")
        m.seekDelay.control = "stop"
        m.seekDelay.control = "start"
    else if m.seeking then
        commitSeek()
    else if key = "down" or key = "options" then
        beginOptions()
    else if key = "OK" or key = "play"
        if m.film.state = "paused" then
            m.film.control = "resume"
        else
            m.film.control = "pause"
        end if
    else if key = "up"
        showHud(m.film.state)
    end if
end sub
