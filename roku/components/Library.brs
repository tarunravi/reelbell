function isSaved(id)
    return m.home.saved[id] = true
end function

sub browse()
    clear(m.sheet)
    m.mode = "library"
    m.items = []
    for each item in m.home.library
        if validId(item.id) then
            if matches(item,m.tab,m.query,m.home.history,m.home.saved) then m.items.Push(item)
        end if
    end for
    if m.cursor >= m.items.Count() then m.cursor = m.items.Count()-1
    if m.cursor < 0 then m.cursor = 0
    m.nav = m.tab
    m.inNav = m.items.Count() = 0
    renderPage()
end sub

sub renderPage()
    clear(m.canvas)
    brand()
    m.tabs = ["Library","Continue","Movies","Series","My list","Search","Settings"]
    m.navGroup = m.canvas.createChild("Group")
    m.hero = m.canvas.createChild("Group")
    m.frames = []
    first = Int(m.cursor/6)*6
    for i = first to first+5
        if i >= m.items.Count() then exit for
        item = m.items[i]
        x = 66 + (i mod 6)*194
        frame = panel(m.canvas,x-5,318,184,271,m.ink)
        m.frames.Push(frame)
        panel(m.canvas,x,323,174,261,"0x20232cff")
        panel(m.canvas,x+14,352,38,4,m.red)
        fallback = label(m.canvas,x+14,366,146,155,item.title,22,m.white,true)
        fallback.wrap = true
        art = m.canvas.createChild("Poster")
        art.translation = [x,323]
        art.width = 174
        art.height = 261
        art.loadWidth = 348
        art.loadHeight = 522
        art.loadDisplayMode = "scaleToFill"
        art.uri = m.prefs.base + "/tv/image/" + item.id
        rec = m.home.history[item.id]
        if resumeAt(rec) > 0 then
            panel(m.canvas,x,578,174,6,"0x474a53ff")
            panel(m.canvas,x,578,174*rec.position/rec.duration,6,m.red)
        else if rec <> invalid then
            if rec.done then
                panel(m.canvas,x,551,100,33,"0x0c0e12ef")
                label(m.canvas,x+9,551,90,33,"Watched",17,m.white)
            end if
        end if
        caption = item.title
        if item.episode <> "" then caption = item.episode + "   " + caption
        label(m.canvas,x,594,176,36,caption,18,m.white,true)
    end for
    selection()
end sub

sub selection()
    clear(m.navGroup)
    clear(m.hero)
    widths = [114,132,111,98,101,106,112]
    x = 438
    for i = 0 to 6
        color = m.dim
        if i = m.tab then
            color = m.white
            panel(m.navGroup,x,79,widths[i]-30,3,m.red)
        end if
        if m.inNav and i = m.nav then
            panel(m.navGroup,x-12,34,widths[i]-6,44,m.white)
            color = m.ink
        end if
        label(m.navGroup,x,34,widths[i]-10,44,m.tabs[i],20,color,true)
        x += widths[i]
    end for
    for i = 0 to m.frames.Count()-1
        m.frames[i].color = m.ink
        if not m.inNav and i = (m.cursor mod 6) then m.frames[i].color = m.red
    end for
    section = m.tabs[m.tab]
    if m.tab = 5 then section = "Search   /   " + m.query
    if m.items.Count() = 0 then
        empty = ["Your library is empty","No unfinished titles","No movies yet","No series yet","Save a title to see it here","No matches for “" + m.query + "”"]
        label(m.hero,66,230,1120,74,empty[m.tab],40,m.white,true)
        label(m.hero,66,310,1110,44,"Choose a section above or refresh your library in Settings.",24,m.dim)
        return
    end if
    e = m.items[m.cursor]
    meta = e.kind
    if e.year <> invalid then
        if e.year.ToStr() <> "" then meta += "    /    " + e.year.ToStr()
    end if
    if e.episode <> "" then meta += "    /    " + e.episode
    if e.genres <> invalid then
        for each genre in e.genres
            meta += "    /    " + genre
        end for
    end if
    if isSaved(e.id) then meta += "    /    In My list"
    label(m.hero,66,116,1140,36,meta,20,m.red,true)
    label(m.hero,64,151,1150,69,e.title,48,m.white,true)
    about = e.overview
    if about = invalid or about = "" then about = "Press OK for playback options and My list."
    desc = label(m.hero,67,221,1100,65,about,22,m.dim)
    desc.wrap = true
    desc.maxLines = 2
    label(m.hero,66,639,470,35,section + "     " + (m.cursor+1).ToStr() + " / " + m.items.Count().ToStr(),19,m.dim)
    hint = "OK   Details      Play   Watch      Up   Menu      Down   More"
    if m.inNav then hint = "OK   Select      Down   Browse"
    keys = label(m.hero,530,639,682,35,hint,19,m.dim)
    keys.horizAlign = "right"
end sub

sub moveCursor(delta)
    dest = m.cursor + delta
    if delta = 6 and dest >= m.items.Count() then dest = m.items.Count()-1
    if dest < 0 or dest >= m.items.Count() then return
    page = Int(m.cursor/6)
    m.cursor = dest
    if page = Int(dest/6) then
        selection()
    else
        renderPage()
    end if
end sub

sub navigation(key)
    if m.inNav then
        if key = "left" then m.nav = (m.nav+6) mod 7
        if key = "right" then m.nav = (m.nav+1) mod 7
        if key = "down" and m.items.Count() > 0 then m.inNav = false
        if key = "OK" then
            if m.nav = 6 then
                settings()
                return
            else if m.nav = 5 then
                keyboard("search","Search by title or episode",m.query)
                return
            end if
            m.tab = m.nav
            m.cursor = 0
            browse()
            return
        end if
        selection()
    else if key = "up" or key = "back"
        m.nav = m.tab
        m.inNav = true
        selection()
    else if key = "left"
        moveCursor(-1)
    else if key = "right"
        moveCursor(1)
    else if key = "down" or key = "fastforward"
        moveCursor(6)
    else if key = "rewind"
        moveCursor(-6)
    else if key = "OK" or key = "play"
        openTitle(m.items[m.cursor],key = "play")
    end if
end sub

sub menu(kind,title,choices,selected=0)
    m.mode = kind
    m.choices = choices
    m.selected = selected
    m.heading = title
    drawMenu()
end sub

sub drawMenu()
    clear(m.sheet)
    panel(m.sheet,0,0,1280,720,"0x050609b0")
    panel(m.sheet,516,0,764,720,"0x12151bff")
    panel(m.sheet,566,70,50,5,m.red)
    label(m.sheet,566,90,650,66,m.heading,34,m.white,true)
    for i = 0 to m.choices.Count()-1
        y = 178 + i*57
        color = m.white
        if i = m.selected then
            panel(m.sheet,561,y,650,51,m.white)
            color = m.ink
        end if
        label(m.sheet,581,y,610,51,m.choices[i],22,color,true)
    end for
    hint = "OK   Select      Back   Return"
    if m.mode = "options" or m.mode = "settings" then hint = "Left / Right   Change      OK   Select      Back   Return"
    label(m.sheet,566,636,660,36,hint,19,m.dim)
end sub

function toggleName(enabled)
    if enabled then return "On"
    return "Off"
end function

sub settings(at=0)
    menu("settings","Settings",["Default speed     " + m.rates[m.prefs.speed] + "x","Resume on Play     " + toggleName(m.prefs.resume),"Autoplay next episode     " + toggleName(m.prefs.auto),"Refresh library","Disconnect     " + m.prefs.base],at)
end sub

sub choose(delta)
    i = m.selected
    if m.mode = "settings" then
        if i < 3 then
            if i = 0 then m.prefs.speed = (m.prefs.speed + delta + 5) mod 5
            if i = 1 then m.prefs.resume = not m.prefs.resume
            if i = 2 then m.prefs.auto = not m.prefs.auto
            enqueue("store",m.prefs)
            settings(i)
        else if i = 3 then
            fetch("home")
        else
            menu("unlink","Forget this server?",["Cancel","Disconnect this Roku"])
        end if
    else if m.mode = "unlink"
        if i = 1 then
            disconnect()
        else
            settings(4)
        end if
    else if m.mode = "offline"
        if i = 0 then
            fetch("home")
        else
            disconnect()
        end if
    else if m.mode = "failed"
        if i = 0 then
            openTitle(m.entry,m.quick)
        else
            browse()
        end if
    else
        playbackChoice(i,delta)
    end if
end sub

function onKeyEvent(key,press)
    if not press then return false
    dismiss()
    if m.mode = "busy" then
        if key = "back" then
            if m.action = "load" or m.action = "pair" or m.action = "save" then return true
            m.job.unobserveField("reply")
            m.job.control = "stop"
            m.job = invalid
            if m.home = invalid then
                setup()
            else
                browse()
            end if
        end if
    else if m.mode = "setup"
        if key = "back" then return false
        if key = "OK" then keyboard("server","TV address from Cuehouse Settings",m.prefs.base)
    else if m.mode = "library"
        if key = "back" and m.inNav then return false
        navigation(key)
    else if m.mode = "player"
        playerKey(key)
    else if key = "back"
        if m.mode = "offline" and m.home = invalid then return false
        if m.mode = "options" then
            closeOptions()
        else if m.mode = "unlink"
            settings(4)
        else
            browse()
        end if
    else if key = "up" or key = "down"
        d = 1
        if key = "up" then d = -1
        m.selected = (m.selected + d + m.choices.Count()) mod m.choices.Count()
        drawMenu()
    else if key = "OK"
        choose(1)
    else if key = "left" or key = "right"
        if (m.mode = "settings" and m.selected < 3) or (m.mode = "options" and m.selected < 3) then
            d = 1
            if key = "left" then d = -1
            choose(d)
        end if
    else
        return false
    end if
    return true
end function
