sub init()
    m.top.functionName = "execute"
end sub

sub execute()
    job = m.top.request
    if job.action = "load" or job.action = "store" then
        reg = CreateObject("roRegistrySection", "Cuehouse")
        if job.action = "load" then
            data = {}
            if reg.Exists("device") then data = ParseJson(reg.Read("device"))
            m.top.reply = {status:200, data:data}
        else
            ok = reg.Write("device", FormatJson(job.body))
            if ok then ok = reg.Flush()
            m.top.reply = {status:200, data:{ok:ok}}
        end if
        return
    end if

    port = CreateObject("roMessagePort")
    req = CreateObject("roUrlTransfer")
    req.SetMessagePort(port)
    req.SetCertificatesFile("common:/certs/ca-bundle.crt")
    req.SetUrl(job.base + "/tv/" + job.action)
    if job.action <> "pair" then req.AddHeader("Authorization", "Bearer " + job.token)
    if job.body = invalid then
        issued = req.AsyncGetToString()
    else
        req.AddHeader("Content-Type", "application/json")
        issued = req.AsyncPostFromString(FormatJson(job.body))
    end if
    result = {status:0}
    if issued then
        msg = wait(20000, port)
        if msg = invalid then
            req.AsyncCancel()
        else
            result.status = msg.GetResponseCode()
            if result.status = 200 then result.data = ParseJson(msg.GetString())
        end if
    end if
    m.top.reply = result
end sub
