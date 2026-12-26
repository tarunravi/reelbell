function origin(raw)
    base = LCase(raw.Trim())
    if Instr(1, base, "://") = 0 then base = "http://" + base
    if Right(base, 1) = "/" then base = Left(base, Len(base)-1)
    rx = CreateObject("roRegex", "^http://([0-9]{1,3})[.]([0-9]{1,3})[.]([0-9]{1,3})[.]([0-9]{1,3})(:19250)?$", "")
    parts = rx.Match(base)
    if parts.Count() < 5 then return ""
    for i = 1 to 4
        if Val(parts[i]) > 255 then return ""
        if Len(parts[i]) > 1 and Left(parts[i],1) = "0" then return ""
    end for
    a = Val(parts[1])
    b = Val(parts[2])
    if a <> 10 and not (a = 172 and b >= 16 and b <= 31) and not (a = 192 and b = 168) then return ""
    if Instr(8, base, ":") = 0 then base += ":19250"
    return base
end function

function validId(id)
    return CreateObject("roRegex", "^[a-f0-9]{32}$", "").IsMatch(id)
end function

function stamp(seconds)
    t = Int(seconds)
    mins = Int(t/60)
    prefix = mins.ToStr()
    if mins >= 60 then prefix = Int(mins/60).ToStr() + ":" + Right("00" + (mins mod 60).ToStr(),2)
    return prefix + ":" + Right("00" + (t mod 60).ToStr(),2)
end function

function resumeAt(record)
    if record = invalid then return 0
    if record.done = true or record.position = invalid then return 0
    if record.position < 0 or record.position >= record.duration then return 0
    return Int(record.position)
end function

function nextItem(entry, library)
    if entry.kind <> "Series" then return invalid
    rx = CreateObject("roRegex", "^S([0-9]+)E([0-9]+)$", "i")
    current = rx.Match(entry.episode)
    if current.Count() <> 3 then return invalid
    found = invalid
    for each item in library
        if item.kind = "Series" and item.title = entry.title and item.year = entry.year then
            parts = rx.Match(item.episode)
            if parts.Count() = 3 then
                if Val(parts[1]) = Val(current[1]) and Val(parts[2]) = Val(current[2])+1 then
                    if found <> invalid then return invalid
                    found = item
                end if
            end if
        end if
    end for
    return found
end function

function matches(entry, sectionIndex, query, history, saved)
    if sectionIndex = 1 then return resumeAt(history[entry.id]) > 0
    if sectionIndex = 2 then return entry.kind = "Movie"
    if sectionIndex = 3 then return entry.kind = "Series"
    if sectionIndex = 4 then return saved[entry.id] <> invalid and saved[entry.id] <> false
    if sectionIndex = 5 then return Instr(1, LCase(entry.title + " " + entry.episode), LCase(query)) > 0
    return true
end function

function mediaPath(id, start, rate, audio, subtitle)
    path = "/tv/play/" + id + "?start=" + Int(start).ToStr() + "&speed=" + rate
    if audio <> invalid then path += "&audio=" + audio.index.ToStr()
    if subtitle <> invalid then path += "&subtitle=" + subtitle.index.ToStr()
    return path
end function

function sourceTime(start, elapsed, rate, duration)
    t = Int(start + elapsed * Val(rate))
    if t > duration then return Int(duration)
    if t < 0 then return 0
    return t
end function
