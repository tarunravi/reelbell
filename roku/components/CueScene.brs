sub init()
    m.top.backgroundURI = ""
    m.top.backgroundColor = "0x0c0e12ff"
    for each key in ["canvas","sheet","film","hud","fade","seekDelay","watchdog","notice","message","toast"]
        m[key] = m.top.findNode(key)
    end for
    m.fade.observeField("fire","hideHud")
    m.seekDelay.observeField("fire","commitSeek")
    m.watchdog.observeField("fire","streamFailed")
    m.toast.observeField("fire","dismiss")
    m.white = "0xfaf6eeff"
    m.dim = "0xa9aebaff"
    m.ink = "0x0c0e12ff"
    m.red = "0xff553dff"
    m.rates = ["0.75","1","1.25","1.5","2"]
    m.prefs = {base:"",token:"",speed:1,auto:false,resume:true}
    m.tab = 0
    m.cursor = 0
    m.query = ""
    m.playing = false
    m.queue = []
    m.top.SetFocus(true)
    fetch("load")
end sub

sub clear(group)
    group.removeChildrenIndex(group.getChildCount(),0)
end sub

function panel(group,x,y,w,h,color)
    n = group.createChild("Rectangle")
    n.translation = [x,y]
    n.width = w
    n.height = h
    n.color = color
    return n
end function

function label(group,x,y,w,h,value,size,color,bold=false)
    n = group.createChild("Label")
    n.translation = [x,y]
    n.width = w
    n.height = h
    n.vertAlign = "center"
    n.color = color
    n.text = value
    face = CreateObject("roSGNode","Font")
    face.uri = "pkg:/fonts/dm400.ttf"
    if bold then face.uri = "pkg:/fonts/dm700.ttf"
    face.size = size
    n.font = face
    return n
end function

sub brand()
    mark = m.canvas.createChild("Poster")
    mark.translation = [64,36]
    mark.width = 42
    mark.height = 42
    mark.uri = "pkg:/images/cue.png"
    label(m.canvas,116,30,195,54,"Cuehouse",32,m.white,true)
end sub

sub dismiss()
    m.notice.visible = false
end sub

sub notify(value)
    m.message.text = value
    m.notice.visible = true
    m.toast.control = "start"
end sub

function taskFor(action,body,handler)
    task = CreateObject("roSGNode","Gateway")
    task.request = {action:action,base:m.prefs.base,token:m.prefs.token,body:body}
    task.observeField("reply",handler)
    return task
end function

sub fetch(action,body=invalid)
    dismiss()
    m.action = action
    m.mode = "busy"
    clear(m.sheet)
    panel(m.sheet,0,0,1280,720,"0x0c0e12ef")
    label(m.sheet,80,294,1100,50,"Cuehouse",36,m.white,true)
    label(m.sheet,80,354,1100,44,"Connecting to your library…",23,m.dim)
    m.job = taskFor(action,body,"reply")
    m.job.control = "run"
end sub

' Keep device writes and playback checkpoints in order, even across episodes.
sub enqueue(action,body)
    m.queue.Push({action:action,body:body})
    drain()
end sub

sub drain()
    if m.writer <> invalid or m.queue.Count() = 0 then return
    item = m.queue.Shift()
    m.writer = taskFor(item.action,item.body,"written")
    m.writer.control = "run"
end sub

sub written(event)
    r = event.GetData()
    if r.data = invalid then
        notify("Could not sync with Cuehouse. Check your connection.")
    else if r.data.ok <> true
        notify("Could not save changes.")
    end if
    m.writer = invalid
    drain()
end sub

sub reply(event)
    r = event.GetData()
    m.job = invalid
    clear(m.sheet)
    data = r.data
    if m.action = "load" then
        if data <> invalid then m.prefs.Append(data)
        if m.prefs.token <> "" and m.prefs.base <> "" and origin(m.prefs.base) = m.prefs.base then
            fetch("home")
        else
            setup()
        end if
    else if m.action = "pair" then
        if data <> invalid then
            if data.token <> invalid then
                if not CreateObject("roRegex","^[A-Za-z0-9_-]{43}$","").IsMatch(data.token) then
                    setup("Unexpected response. Check your TV address.")
                    return
                end if
                m.prefs.token = data.token
                enqueue("store",m.prefs)
                fetch("home")
                return
            end if
        end if
        setup("Check the address and enter a fresh eight-digit code.")
    else if r.status = 401 or r.status = 403
        disconnect()
        setup("Access expired. Pair again in Cuehouse Settings.")
    else if data = invalid
        if m.action = "home" then
            menu("offline","Server unavailable",["Try again","Change server"])
        else
            if m.action = "save" then
                menu("offline","List change unconfirmed",["Reload library","Change server"])
            else
                menu("failed","Could not open title",["Try again","Return to library"])
            end if
        end if
    else if m.action = "home"
        if data.library = invalid or data.history = invalid or data.saved = invalid then
            menu("offline","Unexpected library response",["Try again","Change server"])
            return
        end if
        m.home = data
        m.agent = CreateObject("roHttpAgent")
        m.agent.SetCertificatesFile("common:/certs/ca-bundle.crt")
        m.agent.AddHeader("Authorization","Bearer " + m.prefs.token)
        m.canvas.setHttpAgent(m.agent)
        browse()
    else if m.action = "save"
        id = m.entry.id
        if data.saved = false then
            m.home.saved.Delete(id)
        else
            m.home.saved[id] = true
        end if
        browse()
    else
        if data.duration = invalid or data.audio = invalid or data.subtitles = invalid then
            menu("failed","Missing playback information",["Try again","Return to library"])
            return
        end if
        prepare(data)
    end if
end sub

sub disconnect()
    m.queue = []
    m.prefs.token = ""
    m.home = invalid
    m.canvas.setHttpAgent(CreateObject("roHttpAgent"))
    m.film.setHttpAgent(CreateObject("roHttpAgent"))
    m.agent = invalid
    m.tab = 0
    m.cursor = 0
    m.query = ""
    enqueue("store",m.prefs)
    setup()
end sub

sub setup(hint="Use a private network you trust. HTTP sends the code and video unencrypted.")
    clear(m.canvas)
    clear(m.sheet)
    brand()
    label(m.canvas,70,160,1120,70,"Bring your library to the big screen",46,m.white,true)
    label(m.canvas,70,246,1140,46,"1    In Cuehouse, open Settings > Connections and find the TV address.",26,m.white)
    label(m.canvas,70,303,1140,46,"2    Select Get pairing code. Enter the TV address and code here.",26,m.white)
    panel(m.canvas,70,415,760,68,m.red)
    address = m.prefs.base
    if address = "" then address = "Enter TV address or private IP"
    label(m.canvas,94,415,700,68,address,25,m.ink,true)
    label(m.canvas,70,504,1100,50,hint,21,m.dim)
    m.mode = "setup"
    m.top.SetFocus(true)
end sub

sub keyboard(field,title,value)
    m.edit = field
    dlg = CreateObject("roSGNode","StandardKeyboardDialog")
    if field = "code" then dlg.keyboardDomain = "numeric"
    dlg.title = title
    dlg.text = value
    dlg.buttons = ["Continue","Cancel"]
    dlg.observeField("buttonSelected","entered")
    m.top.dialog = dlg
end sub

sub entered(event)
    dlg = m.top.dialog
    value = dlg.text.Trim()
    if event.GetData() <> 0 then
        dlg.close = true
        return
    end if
    if m.edit = "server" then
        base = origin(value)
        if base = "" then
            dlg.close = true
            setup("Use the TV address in Settings, such as http://192.168.1.12:19250.")
            return
        end if
        m.prefs.base = base
        dlg.observeField("wasClosed","enterCode")
        dlg.close = true
        return
    end if
    dlg.close = true
    if m.edit = "code" then
        if CreateObject("roRegex","^[0-9]{8}$","").IsMatch(value) then
            fetch("pair",{code:value,name:"Roku"})
        else
            setup("The pairing code must contain eight digits.")
        end if
    else
        m.query = value
        m.tab = 5
        m.cursor = 0
        browse()
    end if
end sub


sub enterCode()
    setup()
    keyboard("code","Pair with " + m.prefs.base + "   /   8 digits","")
end sub
