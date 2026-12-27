'use strict'

// Reuse one player for the watch page and the modal library viewer.
const openPlayer = (() => {
  const find = selector => theater.querySelector(selector)
  const control = name => find('[data-cmd="'+name+'"]')
  const screen = find('.screen'), options = find('#options'), failure = find('.player-error')
  const seek = find('#seek'), volume = find('#volume'), preview = find('.preview')
  const label = (button, text, key) => {
    button.setAttribute('aria-label',text)
    button.title = text+(key?' ('+key+')':'')
  }
  const stamp = seconds => time(seconds).replace(/^00:/,'')
  const percent = value => Math.min(100,Math.max(0,value*100))+'%'
  const position = () => Math.min(current.info.duration, current.pending ?? (current.offset+video.currentTime))
  const target = at => Math.max(0,Math.min(at,current.info.duration-.18))
  let video = find('video'), current, dragging = false, speed = 1
  let idleTimer, spinnerTimer, noteTimer, clickTimer, seekTimer, lastWrite
  let writes = Promise.resolve(), events = new AbortController()

  function playerPosition(){
    if(!current)return 0
    if(current.pending!=null)return current.pending
    if(!current.info?.duration || !Number.isFinite(video.currentTime))return current.start
    return position()
  }
  function signal(name,extra={}){
    const callback=current.preferred[name]
    if(typeof callback==='function'){
      callback({entry:current.entry,position:playerPosition(),...extra})
    }
  }
  let stallTimer, hls
  function watchPlayback(){
    // Pause and autoplay restrictions suspend this timer.
    clearTimeout(stallTimer)
    if((!current.inline && !current.hls) || current.failed)return
    stallTimer=setTimeout(()=>{
      error('Playback timed out. Try again or choose another source.')
    },current.preferred.timeoutMs || (current.hls || current.remote&&current.encode ? 35000 : 15000))
  }

  const languages=document.createElement('button')
  languages.hidden=true
  languages.dataset.cmd='languages'
  languages.setAttribute('aria-controls','options')
  languages.setAttribute('aria-expanded','false')
  label(languages,'Audio and subtitles')
  languages.innerHTML='<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M5 4h14a3 3 0 0 1 3 3v10a3 3 0 0 1-3 3H5a3 3 0 0 1-3-3V7a3 3 0 0 1 3-3Z M6 12h2m4 0h6M6 16h6m4 0h2"/></svg>'
  control('settings').before(languages)
  const tracks=document.createElement('div')
  tracks.className='track-options'
  options.append(tracks)
  function drawQuality(){
    if(!current?.info)return
    const auto=current.remote?'Auto':'Original'
    const height=video.videoHeight || current.height || current.info.height || sourceHeight(current.entry)
    const choices=playbackChoices(current,hls?.levels,height)
    const fixed=current.remote && choices.size<=1 && (!hls||!choices.size)
    find('#quality-current').textContent=[height?height+'p':'',fixed?'Single resolution':''].filter(Boolean).join(' · ')
    const panel=document.querySelector('#player-sources')
    const sources=current.inline?current.preferred.alternatives?.()||[]:[]
    panel.hidden=!sources.length
    panel.replaceChildren()
    if(sources.length){
      const heading=document.createElement('strong')
      heading.textContent='Sources'
      panel.append(heading)
      sources.forEach((row,i)=>{
        const b=document.createElement('button')
        b.dataset.version=choiceKey(row)
        b.textContent=[(i+1)+'. '+row.source,watchVersion(row.language),row.measured?row.measured+'p':row.quality].filter(Boolean).join(' · ')
        b.setAttribute('aria-pressed',String(row===current.preferred.source))
        panel.append(b)
      })
    }
    const list=find('#quality-list')
    list.replaceChildren()
    if(fixed){
      const button=document.createElement('button')
      button.textContent=height?height+'p':'Original'
      button.disabled=true
      button.setAttribute('aria-pressed','true')
      list.append(button)
      return
    }
    const selected=current.remote?current.quality:current.height
    for(const value of [0,...[...choices.keys()].sort((a,b)=>b-a)]){
      const button=document.createElement('button')
      button.dataset.quality=value
      button.textContent=value?value+'p':auto
      button.setAttribute('aria-pressed',String(value===(choices.has(selected)?selected:0)))
      list.append(button)
    }
  }
  function selectQuality(value){
    const {preferred}=current
    const choices=playbackChoices(current,hls?.levels,video.videoHeight)
    const choice=choices.get(value)
    if(value && !choice)return
    settings(false)
    if(preferred.playback)preferred.playback.quality=value
    if(!current.remote){
      if(current.height===value)return
      current.height=value
      changeMode(current.encode)
      return
    }
    current.quality=value
    if(hls && (!value || choice?.level!=null)){
      hls.autoLevelCapping=value?-1:current.cap
      hls.currentLevel=value?choice.level:-1
    }else{
      const row=value?choice?.row:preferred.alternatives?.().find(item=>
        item.entry.kind==='Stream' && item.language===preferred.source?.language)
      if(row && row!==preferred.source)preferred.onSource(row,playerPosition(),video.paused)
    }
  }

  function drawTracks(){
    const {preferred,entry,info,extra}=current
    const audio=info.audio||[], subs=info.subtitles||[]
    languages.hidden=false
    languages.classList.toggle('captioned',current.subtitle!=null || extra!=null)
    const active=tracks.contains(document.activeElement)?document.activeElement:null
    tracks.replaceChildren()
    function group(name){
      const box=document.createElement('div'),title=document.createElement('strong')
      box.setAttribute('role','group')
      box.setAttribute('aria-label',name)
      title.textContent=name
      box.append(title)
      tracks.append(box)
      return box
    }
    function option(box,key,index,label,pressed){
      const button=document.createElement('button')
      button.textContent=label
      button.dataset[key]=index??'off'
      if(pressed!=null)button.setAttribute('aria-pressed',String(pressed))
      box.append(button)
      if(active?.dataset[key]===button.dataset[key])button.focus({preventScroll:true})
    }
    function hint(box,text){
      const p=document.createElement('p')
      p.textContent=text
      box.append(p)
    }
    if(audio.length){
      const box=group('Audio')
      for(const row of audio)option(box,'audio',row.index,row.label,current.audio===row.index)
    }
    const versions=new Map()
    for(const row of preferred.alternatives?.()||[]){
      if(row.language && (!versions.has(row.language) || row===preferred.source))
        versions.set(row.language,row)
    }
    if(versions.size>1){
      const box=group('Versions')
      for(const row of versions.values())option(box,'version',choiceKey(row),(preferred.playback?watchVersion:versionLabel)(row.language),row===preferred.source)
    }
    const box=group('Subtitles')
    if(overlaid(entry))hint(box,'Portuguese subtitles in the picture stay visible. Added subtitles appear at the top.')
    option(box,'subtitle',null,'Off',current.subtitle==null && extra==null)
    for(const row of subs)option(box,'subtitle',row.index,row.label,current.subtitle===row.index && extra==null)
    current.extras.forEach((row,i)=>option(box,'extra',i,row.label,extra===i))
    if(current.files.imported)option(box,'extra','file',current.files.imported.label,extra==='file')
    if(current.searching)hint(box,'Looking for English subtitles…')
    else if((state.languages?.sub??'en')==='en' && !subs.some(isEnglishTrack) && !current.extras.length)hint(box,'No separate English track found.')
    if(preferred.subtitles&&!current.searching)option(box,'search',1,'Find English subtitles')
    option(box,'import',1,'Add a subtitle file…')
  }
  const overlaid=entry=>entry.language==='Sub · PT'
  function clearExtra(){
    const el=video.querySelector('track[data-extra]')
    if(!el)return
    el.onload=el.onerror=null
    el.track.mode='disabled'
    if(el.src.startsWith('blob:'))URL.revokeObjectURL(el.src)
    el.remove()
  }
  function attachExtra(){
    clearExtra()
    const row=current.extra==='file'?current.files.imported:current.extras[current.extra]
    if(!row)return
    const el=document.createElement('track')
    el.dataset.extra=current.extra
    el.kind='subtitles'
    el.label=row.label
    el.srclang=row.language
    el.onerror=()=>{
      if(el.parentNode!==video)return
      const next=current.extra===0 && current.extras.length>1
      clearExtra()
      current.extra=null
      if(next)return chooseExtra(1)
      drawTracks()
      note('Couldn’t load subtitles. Try another track.')
    }
    el.onload=()=>{
      if(el.parentNode!==video)return
      const cues=Array.from(el.track.cues||[])
      if(!cues.length)return el.onerror()
      for(const cue of cues){
        if(cue.endTime<=current.offset)el.track.removeCue(cue)
        else{
          cue.startTime=Math.max(0,cue.startTime-current.offset)
          cue.endTime-=current.offset
          if(overlaid(current.entry))cue.line=1
        }
      }
      el.track.mode='showing'
    }
    el.src=row.text?URL.createObjectURL(new Blob([row.text],{type:'text/vtt'})):row.url
    video.append(el)
    el.track.mode='hidden'
  }
  function chooseExtra(index){
    current.extra=index
    current.subtitle=null
    if(current.remote)selectStreamTrack({subtitle:'off'})
    else showSubtitles()
    attachExtra()
    drawTracks()
  }
  function importSubtitles(){
    const session=current,input=document.createElement('input')
    input.type='file'
    input.accept='.vtt,.srt'
    input.onchange=async()=>{
      if(!input.files.length)return
      try{
        const file=await readSubtitleFile(input.files[0])
        if(current!==session)return
        session.files.imported=file
        session.files.selectedFile=true
        chooseExtra('file')
      }catch(e){if(current===session)note(e.message)}
    }
    input.click()
  }
  function autoCaptions(){
    const {preferences,entry,extras,files,info}=current
    if(current.extra!=null || files.selectedFile || !extras.length || !info.duration)return
    if(preferences.captionMode==='english' ||
      (preferences.captionMode==='auto' && hasVersion(entry,'Sub') && current.subtitle==null)){
      chooseExtra(extras[files.englishIndex]?files.englishIndex:preferredTiming(extras,info.duration))
    }
  }
  async function lookupCaptions(session,refresh=false){
    if(session.files.selectedFile && session.files.imported)chooseExtra('file')
    if(!session.preferred.subtitles || (!refresh&&session.info.subtitles?.some(isEnglishTrack)))return
    session.searching=true
    drawTracks()
    try{
      const rows=await session.preferred.subtitles(refresh)
      if(Array.isArray(rows))session.extras=rows.filter(row=>row?.language==='en' && /^\/subtitle\/[a-f0-9]{32}\.vtt$/.test(row.url))
    }catch{/* The file picker remains available offline. */}
    session.searching=false
    if(current!==session || current.failed)return
    autoCaptions()
    drawTracks()
  }
  function showSubtitles(){
    for(const old of video.querySelectorAll('track')){
      old.track.mode='disabled'
      old.remove()
    }
    syncSubtitles()
  }
  function syncSubtitles(){
    if(current.remote || current.extra!=null || current.subtitle==null)return
    const at=position(),start=Math.floor(at/60)*60
    for(const old of video.querySelectorAll('track')){
      if(Number(old.dataset.at)<start || Number(old.dataset.at)>start+60){
        old.track.mode='disabled'
        old.remove()
      }
    }
    if(start<current.info.duration)loadCaptions(start)
    if(at-start>=30&&start+60<current.info.duration)loadCaptions(start+60)
  }
  function loadCaptions(start){
    if(video.querySelector('track[data-at="'+start+'"]'))return
    const selected=current.info.subtitles?.find(row=>row.index===current.subtitle)
    if(!selected)return
    const element=document.createElement('track')
    element.dataset.at=start
    element.kind='subtitles'
    element.label=selected.label
    element.srclang=selected.language
    element.onload=()=>{
      if(element.parentNode!==video)return
      const track=element.track
      // Clip to adjacent windows before shifting to the transcoded segment's zero.
      for(const cue of Array.from(track.cues||[])){
        const a=Math.max(current.offset,start,cue.startTime),b=Math.min(cue.endTime,start+60)
        if(b<=a)track.removeCue(cue)
        else{
          cue.startTime=a-current.offset
          cue.endTime=b-current.offset
        }
      }
      track.mode='showing'
    }
    element.onerror=()=>{
      if(element.parentNode!==video)return
      current.subtitle=null
      showSubtitles()
      drawTracks()
      note('Subtitles couldn’t load. Try another track.')
    }
    element.src='/captions/'+current.entry.id+'?track='+selected.index+'&at='+start
    video.append(element)
    element.track.mode='hidden'
  }
  function clearSidecar(){
    const old=video.querySelector('track[data-sidecar]')
    if(!old)return
    old.onload=old.onerror=null
    old.track.mode='disabled'
    old.remove()
  }
  function loadSidecar(failed=new Set()){
    clearSidecar()
    const selected=current.captions[current.subtitle]
    if(!selected)return
    const element=document.createElement('track')
    element.dataset.sidecar=selected.index
    element.kind='subtitles'
    element.label=selected.label
    element.srclang=selected.language
    element.onerror=()=>{
      if(element.parentNode!==video)return
      failed.add(selected.index)
      const available=current.captions.filter(row=>!failed.has(row.index))
      const next=available.find(row=>row.language===selected.language)
      current.subtitle=next?.index??null
      loadSidecar(failed)
      drawTracks()
      note(next?'Trying '+next.label+' subtitles.':'No subtitle track could load.')
    }
    element.onload=()=>{
      if(element.parentNode!==video)return
      const cues=Array.from(element.track.cues||[])
      if(!cues.some(cue=>cue.endTime>cue.startTime && cue.text?.trim())){
        element.onerror()
        return
      }
      element.track.mode='showing'
    }
    element.src='/hls/'+current.entry.id+'/caption-'+selected.index+'.vtt'
    video.append(element)
    element.track.mode='hidden'
  }
  function streamTracks(){
    const rows=list=>Array.from(list||[],(track,index)=>({
      index,language:track.lang||track.language,label:track.name||track.label||track.lang||track.language||'Track '+(index+1)
    }))
    const audio=hls?hls.audioTracks:video.audioTracks
    const subs=hls?hls.subtitleTracks:Array.from(video.textTracks).filter(track=>track!==video.querySelector('[data-extra]')?.track)
    current.info.audio=rows(audio)
    current.info.subtitles=current.captions||rows(subs)
    current.audio=hls?hls.audioTrack:Array.from(audio||[]).findIndex(t=>t.enabled)
    if(!current.captions){
      const sub=hls?hls.subtitleTrack:Array.from(subs).findIndex(t=>t.mode==='showing')
      current.subtitle=current.extra!=null || sub<0?null:sub
    }
    drawTracks()
  }
  function selectStreamTrack({audio,subtitle}){
    if(audio!==undefined){
      if(hls)hls.audioTrack=Number(audio)
      else video.audioTracks[Number(audio)].enabled=true
    }else if(current.captions){
      current.subtitle=subtitle==='off'?null:Number(subtitle)
      loadSidecar()
    }else if(hls){
      hls.subtitleTrack=subtitle==='off'?-1:Number(subtitle)
    }else{
      Array.from(video.textTracks).forEach((track,index)=>{
        track.mode=index===Number(subtitle)?'showing':'disabled'
      })
    }
    streamTracks()
  }
  function selectTrack(button){
    if(button.dataset.search)return lookupCaptions(current,true)
    const {version,extra,subtitle}=button.dataset
    if(version){
      const row=current.preferred.alternatives().find(row=>choiceKey(row)===version)
      if(row)current.preferred.onSource(row,playerPosition(),video.paused)
      return
    }
    if(subtitle!==undefined || extra!==undefined){
      current.files.selectedFile=extra==='file'
      current.files.englishIndex=extra!==undefined && extra!=='file'?Number(extra):null
      current.preferences.captionMode=subtitle==='off'?'off':extra!==undefined?'english':'manual'
      current.extra=null
      clearExtra()
    }
    if(button.dataset.import)importSubtitles()
    else if(extra!==undefined)chooseExtra(extra==='file'?'file':Number(extra))
    else if(current.remote)selectStreamTrack(button.dataset)
    else if(button.dataset.audio!==undefined){
      const index=Number(button.dataset.audio)
      if(current.audio!==index){
        current.audio=index
        changeMode(current.encode)
      }
    }else{
      current.subtitle=button.dataset.subtitle==='off'?null:Number(button.dataset.subtitle)
      showSubtitles()
      drawTracks()
    }
    settings(false)
    languages.focus({preventScroll:true})
  }

  function wake() {
    screen.classList.remove('quiet')
    clearTimeout(idleTimer)
    if(!video.paused && !dragging && options.hidden && failure.hidden) {
      idleTimer = setTimeout(()=>{
        if(video.paused || !options.hidden || dragging || !failure.hidden)return
        hidePreview()
        screen.classList.add('quiet')
      },2500)
    }
  }
  function note(message) {
    const el = find('.feedback-note')
    el.textContent = message
    el.hidden = false
    clearTimeout(noteTimer)
    noteTimer = setTimeout(()=>el.hidden=true,1600)
  }
  function buffering(active) {
    clearTimeout(spinnerTimer)
    screen.classList.toggle('busy',active)
    find('.loader').hidden = true
    if(active)spinnerTimer = setTimeout(()=>find('.loader').hidden=false,350)
  }
  // A small inline player can be shorter than a single group of options.
  // Move the same controls into the top layer, keeping the video mounted.
  const sheet=document.createElement('dialog'), deck=find('.deck')
  sheet.className='player-sheet'
  sheet.setAttribute('aria-labelledby','player-sheet-title')
  sheet.innerHTML='<div><strong id="player-sheet-title"></strong><button data-dismiss>Done</button></div>'
  screen.append(sheet)
  sheet.oncancel=event=>{event.preventDefault();settings(false)}
  function closeSheet(){
    if(!sheet.open)return
    sheet.close()
    deck.append(options)
  }
  function settings(show, sound=false) {
    if(!show)closeSheet()
    if(!show && options.contains(document.activeElement))screen.focus({preventScroll:true})
    options.hidden = !show
    options.classList.toggle('show-tracks',show && sound)
    control('settings').setAttribute('aria-expanded',String(show && !sound))
    languages.setAttribute('aria-expanded',String(show && sound))
    if(show){
      hidePreview()
      if(sound)drawTracks()
      else drawQuality()
      if(theater.classList.contains('inline-player') && !document.fullscreenElement && screen.clientHeight<360){
        find('#player-sheet-title').textContent=sound?'Audio and subtitles':'Playback settings'
        sheet.append(options)
        sheet.showModal()
      }
      options.scrollTop=0
      if(sound && !sheet.open)tracks.querySelector('[aria-pressed=true]')?.focus({preventScroll:true})
    }
    wake()
  }
  function error(message) {
    if(!current || current.failed)return
    if(current.inline || current.hls){
      save()
      current.pending=playerPosition()
      current.started=false
      current.playing=false
      release()
    }
    current.failed=true
    buffering(false)
    settings(false)
    failure.hidden = false
    failure.querySelector('p').textContent = message
    control('fallback').hidden = !current.info || current.encode || current.remote
    screen.classList.add('failed')
    wake()
    signal('onFailure',{message})
  }
  function drawTransport() {
    screen.classList.toggle('paused',video.paused)
    screen.classList.toggle('ended',video.ended)
    label(find('.transport [data-cmd=toggle]'),video.ended?'Replay':video.paused?'Play':'Pause','Space')
    find('.center-play').title = video.ended?'Replay':'Play'
    wake()
  }
  function drawTime(at) {
    const duration = current.info.duration
    if(!duration)return
    let buffered = 0
    for(let i=0;i<video.buffered.length;i++) {
      if(video.buffered.start(i)<=video.currentTime+.25)buffered=video.buffered.end(i)+current.offset
    }
    seek.parentNode.style.setProperty('--progress',percent(at/duration))
    seek.parentNode.style.setProperty('--buffer',percent(buffered/duration))
    find('#elapsed').textContent = stamp(at)
    seek.setAttribute('aria-valuetext',stamp(at)+' of '+stamp(duration))
    if(!dragging)seek.value=at
  }
  function drawSound() {
    const level = video.muted?0:video.volume
    screen.classList.toggle('muted',level===0)
    label(control('mute'),level?'Mute':'Unmute','M')
    volume.value = level
    volume.parentNode.style.setProperty('--progress',percent(level))
    volume.setAttribute('aria-valuetext',Math.round(100*level)+'%')
  }
  function setSpeed(rate) {
    speed=rate
    video.playbackRate=rate
    for(const button of options.querySelectorAll('[data-rate]'))
      button.setAttribute('aria-pressed',String(Number(button.dataset.rate)===rate))
  }
  function save() {
    if(!current?.info || current.entry.id==='sample' || !current.started || !failure.hidden)return
    const id = current.entry.id, duration = current.info.duration
    const done = video.ended && position()>=duration-1
    const at = done?duration:position()
    const previous = state.history[id]
    if(previous?.position===at && previous.done===done && !current.unsaved)return
    current.unsaved=false
    const record = {position:at,duration,done,updated:Date.now()/1000}
    state.history[id] = record
    lastWrite = Date.now()
    // A late periodic write must never undo a pause, a seek or completion.
    writes = writes.then(()=>api('progress',{id,...record})).catch(()=>{
      if(current?.entry.id===id && state.history[id]===record)current.unsaved=true
      const message = 'Couldn’t save your place. Check your connection.'
      if(theater.open)note(message)
      else notify(message)
    })
  }
  function release() {
    clearTimeout(stallTimer)
    clearTimeout(seekTimer)
    clearTimeout(clickTimer)
    dragging=false
    hidePreview()
    // Detach the old listeners before cancelling a pending seek or play().
    events.abort()
    clearExtra()
    clearSidecar()
    if(hls){
      const previous=hls
      hls=null
      previous.destroy()
    }
    events=new AbortController()
    const old=video
    video=document.createElement('video')
    video.playsInline=true
    video.ariaLabel='Video'
    video.muted=old.muted
    video.volume=old.volume
    if(document.pictureInPictureElement===old)document.exitPictureInPicture().catch(()=>{})
    old.replaceWith(video)
    old.pause()
    old.removeAttribute('src')
    old.load()
  }
  function remoteError(){
    return 'This stream couldn’t start. Try again or choose another source.'

  }
  function loadPlaylist(id,at){
    if(!/^[a-f0-9]{32}$/.test(id))throw Error('Invalid stream')
    const prefix='/hls/'+id+'/', master=prefix+'master.m3u8'
    const Hls=window.Hls, source=video
    if(!Hls?.isSupported()){
      if(!source.canPlayType('application/vnd.apple.mpegurl'))throw Error('Unsupported format')
      for(const list of [source.textTracks,source.audioTracks]){
        for(const event of ['addtrack','removetrack','change'])
          list?.addEventListener(event,streamTracks,{signal:events.signal})
      }
      source.src=master
      return
    }
    // The server rewrites each rendition to opaque paths within this stream.
    // Reject other URLs before the stock network loader starts a request.
    const fail=()=>queueMicrotask(()=>{if(source===video)error(remoteError())})
    class StreamLoader extends Hls.DefaultConfig.loader {
      load(context,config,callbacks){
        const url=new URL(context.url,location.href)
        if(url.origin!==location.origin || url.username || url.password || url.search || url.hash ||
           !url.pathname.startsWith(prefix) || !/^(master\.m3u8|[0-9a-f]{32}\.(m3u8|bin))$/.test(url.pathname.slice(prefix.length))){
          fail()
          return
        }
        super.load(context,config,callbacks)
      }
    }
    const limit=Number(/^(\d{3,4})p$/i.exec(current.entry.quality)?.[1])
    const {sub='en',dub='en'}=state.languages||{}
    hls=new Hls({
      audioPreference:dub!=='off'&&hasVersion(current.entry,'Dub')?{lang:dub}:undefined,
      subtitlePreference:sub!=='off'&&!current.captions&&hasVersion(current.entry,'Sub')?{lang:sub}:undefined,
      enableWorker:false,enableInterstitialPlayback:false,lowLatencyMode:false,
      autoStartLoad:!limit,loader:StreamLoader,startPosition:at,renderTextTracksNatively:!current.captions
    })
    const types=Hls.Events
    hls.on(types.MANIFEST_PARSED,(_,data)=>{
      if(source!==video || !hls)return
      // Pin the initial variant before fetching fragments, then allow adaptive downshifts.
      current.cap=data.levels.findLastIndex(level=>level.height>0 && level.height<=limit)
      const manual=data.levels.findLastIndex(level=>level.height>0 && level.height===current.quality)
      if(manual>=0){
        hls.loadLevel=manual
        hls.startLevel=manual
      }else if(current.cap>=0){
        hls.autoLevelCapping=current.cap
        hls.startLevel=current.cap
      }
      if(limit)hls.startLoad(at)
      if(current.inline||!options.hidden)drawQuality()
    })
    hls.on(types.ERROR,(_,data)=>{if(data.fatal)fail()})
    hls.on(types.LEVEL_LOADED,(_,data)=>{if(data.details.live)fail()})
    for(const event of [types.AUDIO_TRACKS_UPDATED,types.AUDIO_TRACK_SWITCHED,
                         types.SUBTITLE_TRACKS_UPDATED,types.SUBTITLE_TRACK_SWITCH]){
      hls.on(event,()=>{if(source===video && hls)streamTracks()})
    }
    hls.loadSource(master)
    hls.attachMedia(source)
  }
  async function play() {
    const source=video
    try{await source.play()}
    catch(e){
      if(source!==video || e.name==='AbortError')return
      if(e.name==='NotAllowedError'){clearTimeout(stallTimer);buffering(false);drawTransport()}
      else if(current.remote)error(remoteError())
      else error('This video didn’t start. Try again or check the file in your library.')
    }
  }

  // Fragmented streams have their own clock. A nonzero start needs accurate decoding
  // because copying a GOP can rewind the picture to the preceding keyframe.
  function load(at, autoplay) {
    release()
    current.failed=false
    if(autoplay)watchPlayback()
    const {entry,info,encode}=current
    const direct=info.direct && !encode && !current.height
    current.offset=direct?0:at
    current.pending=at
    current.direct=direct
    current.started=false
    failure.hidden=true
    screen.classList.remove('failed')
    buffering(true)
    settings(false)
    control('compat').setAttribute('aria-pressed',String(encode))
    control('compat').hidden=!!current.remote
    drawTracks()
    seek.disabled=!info.duration
    seek.max=info.duration || 1
    find('.total').textContent=info.duration?stamp(info.duration):'–:––'
    setSpeed(speed)
    drawTime(at)
    drawSound()
    drawTransport()
    const listen=(event,handler)=>video.addEventListener(event,handler,{signal:events.signal})
    listen('loadedmetadata',()=>{
      if(current.remote&&!encode){
        if(!Number.isFinite(video.duration) || video.duration<=0 || video.duration>604800){
          video.pause()
          error(current.hls?'A seekable video playlist is required.':'This link needs a seekable MP4 file.')
          return
        }
        if(current.hls)streamTracks()
        info.duration=video.duration
        seek.max=info.duration
        seek.disabled=false
        find('.total').textContent=stamp(info.duration)
        at=at>=info.duration?0:target(at)
      }
      // Chromium can accept the AAC track of an unsupported HEVC file on its own.
      if(current.remote && direct && !current.hls && !video.videoWidth){
        current.encode=true
        return load(at,autoplay)
      }
      if(direct && at)video.currentTime=at
      video.playbackRate=speed
      current.pending=null
      autoCaptions()
      if(current.inline||!options.hidden)drawQuality()
    })
    listen('resize',()=>{
      if(current.inline||!options.hidden)drawQuality()
      if(current.playing&&video.videoHeight)signal('onPlaying',{height:video.videoHeight})
    })
    listen('loadeddata',()=>{
      current.started=true
      lastWrite=Date.now()
      if(video.paused)buffering(false)
      if(!dragging)drawTime(position())
    })
    listen('canplay',()=>buffering(false))
    listen('waiting',()=>buffering(true))
    listen('playing',()=>{
      if(current.inline)drawQuality()
      buffering(false)
      drawTransport()
      if(!current.playing){
        current.playing=true
        signal('onPlaying',{height:video.videoHeight})
      }
    })
    listen('play',()=>{watchPlayback();drawTransport()})
    listen('volumechange',drawSound)
    listen('pause',()=>{
      clearTimeout(stallTimer)
      buffering(false)
      drawTransport()
      if(!video.ended)save()
    })
    listen('ended',()=>{
      clearTimeout(stallTimer)
      drawTransport()
      if(position()<info.duration-1){
        save()
        error('The stream ended early. Try again from your last position.')
      }else{
        drawTime(info.duration)
        save()
        signal('onEnded')
      }
    })
    listen('error',()=>error(current.remote?remoteError():'The video couldn’t load. Check the connection or try again.'))
    let lastTime=-1
    listen('timeupdate',()=>{
      if(!video.paused && !video.seeking && video.currentTime!==lastTime){
        lastTime=video.currentTime
        watchPlayback()
      }
      if(!dragging)syncSubtitles()
      if(!dragging)drawTime(position())
      if(Date.now()-lastWrite>10000)save()
    })
    listen('seeked',()=>{if(video.paused)save()})
    listen('progress',()=>{if(!dragging)drawTime(position())})
    const params='?start='+at+(encode||at>0?'&encode=1':'')+(current.audio==null?'':'&audio='+current.audio)
      +(current.height?'&height='+current.height:'')
    if(current.hls){
      try{loadPlaylist(entry.id,at)}
      catch{return error(remoteError())}
      if(current.captions)loadSidecar()
    }else{
      const path=current.remote?'/watch/'+entry.id+(encode?'?compat='+at.toFixed(3):''):direct?'/play/'+entry.id:'/stream/'+entry.id+params
      // Keep byte-range MP4 and online sources on their existing playback paths.
      const webkit=!!window.ManagedMediaSource || navigator.vendor==='Apple Computer, Inc.'
      if(direct || !webkit ||
        !attachFragments(video,path,info.audio?.length,info.duration-at,events.signal,
          ()=>error('Playback interrupted. Try again or switch to compatibility mode.')))video.src=path
      if(current.captions)loadSidecar()
      else if(current.subtitle!=null)showSubtitles()
    }
    if(current.extra!=null)attachExtra()
    if(autoplay)play()
  }
  async function open(entry, start=0, preferred={}) {
    const stage=document.getElementById('watch-stage')
    const inline=!!stage
    if(current && (current.inline!==inline || (inline && theater.parentNode!==stage)))teardownPlayer()
    if(current){save();release()}
    firstTap=false
    modal.close()
    const session=current={entry,start,preferred,inline,encode:false,remote:entry.kind==='Stream'}
    session.files=preferred.session||{}
    if(preferred.session)preferred.session.refreshQuality=()=>{if(current===session)drawQuality()}
    session.preferences=preferred.playback||{captionMode:'auto'}
    session.quality=session.preferences.quality||0
    session.height=0
    session.cap=-1
    session.extras=[]
    session.hls=session.remote && entry.hls===true
    if(inline && theater.parentNode!==stage)stage.replaceChildren(theater)
    theater.classList.toggle('inline-player',inline && !theater.classList.contains('window-player'))
    control('back').hidden=inline
    const episode=/^S(\d+)E(\d+)$/i.exec(entry.episode)
    const subtitle=episode?'Season '+Number(episode[1])+'  ·  Episode '+Number(episode[2]):[entry.kind,entry.year].filter(Boolean).join('  ·  ')
    find('.playing-title small').textContent=session.remote&&!episode?'Streaming':subtitle
    find('#now-playing').textContent=entry.title
    const next=!inline && episode && items.find(row=>{
      if(row.title!==entry.title || row.kind!==entry.kind || row.year!==entry.year)return false
      const match=/^S(\d+)E(\d+)$/i.exec(row.episode)
      return match && Number(match[1])===Number(episode[1]) && Number(match[2])===Number(episode[2])+1
    })
    session.next=next
    languages.hidden=true
    control('next').hidden=!next && !preferred.onNext
    if(next || preferred.onNext){
      label(control('next'),next?'Next episode · '+next.episode:'Next episode')
      control('next').querySelector('span').textContent='Next episode'
    }
    control('pip').hidden=!document.pictureInPictureEnabled || !video.requestPictureInPicture
    control('full').hidden=!inline && !document.fullscreenEnabled
    find('.feedback-note').hidden=failure.hidden=true
    screen.className='screen paused'
    control('fit').setAttribute('aria-pressed','false')
    find('#elapsed').textContent=find('.total').textContent='–:––'
    seek.disabled=true
    seek.parentNode.style.setProperty('--progress','0%')
    seek.parentNode.style.setProperty('--buffer','0%')
    buffering(true)
    settings(false)
    if(!theater.open){
      if(inline)theater.show()
      else theater.showModal()
    }
    screen.focus({preventScroll:true})
    watchPlayback()
    try{
      if(session.remote){
        session.info={direct:true,duration:0}
        if(Array.isArray(entry.captions) && entry.captions.length){
          session.captions=entry.captions.map(({language,label},index)=>({language,label,index}))
          session.info.subtitles=session.captions
          const track=session.captions.find(isEnglishTrack)??session.captions[0]
          const mode=session.preferences.captionMode
          session.subtitle=(mode==='english'||(mode==='auto'&&hasVersion(entry,'Sub')))?track?.index??null:null
        }
        load(start,!preferred.paused)
        lookupCaptions(session)
        return
      }
      const info=await api('probe/'+entry.id)
      if(current!==session || session.failed || !theater.open)return
      if(!Number.isFinite(info.duration)||info.duration<=0)throw Error('No duration')
      session.info=info
      const pick=(rows,index,language)=>rows?.find(row=>row.index===index ||
        (language && language!=='und' && row.language===language))?.index
      session.audio=pick(info.audio,preferred.audio,preferred.audioLanguage)??info.defaultAudio
      session.subtitle=pick(info.subtitles,preferred.subtitle,preferred.subtitleLanguage)??null
      if(session.preferences.captionMode==='off')session.subtitle=null
      if([360,480,720,1080].includes(session.quality) && session.quality<info.height)session.height=session.quality
      load(start>=info.duration?0:target(start),!preferred.paused)
      lookupCaptions(session)
    }catch{
      if(current===session && theater.open)error('Can’t open this title. Check that the file is still in your library.')
    }
  }
  function jump(at) {
    if(!current?.info?.duration || !failure.hidden)return
    at=target(at)
    wake()
    current.pending=at
    drawTime(at)
    clearTimeout(seekTimer)
    // Collapse repeated keyboard skips into a single decoder seek.
    seekTimer=setTimeout(()=>{
      if(current.direct && video.readyState){
        current.pending=null
        video.currentTime=at
      }else load(at,!video.paused)
    },current.direct?75:130)
  }
  function toggle() {
    if(!current?.info || !failure.hidden)return
    if(video.ended)load(0,true)
    else if(video.paused)play()
    else video.pause()
  }
  // Debounce hover and allow at most one preview request at a time.
  let frameTimer, wanted, loading=false
  function hidePreview(){
    clearTimeout(frameTimer)
    preview.hidden=true
    wanted=null
    preview.querySelector('span').replaceChildren()
  }
  function fetchFrame(){
    if(loading || !wanted)return
    loading=true
    const url=wanted, image=new Image()
    image.alt=''
    image.onload=image.onerror=()=>{
      loading=false
      if(wanted===url && image.naturalWidth)preview.querySelector('span').replaceChildren(image)
      if(wanted && wanted!==url)fetchFrame()
    }
    image.src=url
  }
  function showPreview(fraction){
    if(!current?.info || !options.hidden)return
    const at=Math.min(Math.floor(fraction*current.info.duration),Math.ceil(current.info.duration)-1)
    preview.hidden=false
    preview.style.setProperty('--at',percent(fraction))
    preview.querySelector('b').textContent=stamp(at)
    const url='/frame/'+current.entry.id+'?at='+at
    if(current.remote || url===wanted)return
    wanted=url
    preview.querySelector('span').replaceChildren()
    clearTimeout(frameTimer)
    frameTimer=setTimeout(fetchFrame,125)
  }
  seek.onpointermove=ev=>{
    if(ev.pointerType==='touch' && !dragging)return
    const box=seek.getBoundingClientRect()
    showPreview(Math.max(0,Math.min(1,(ev.clientX-box.left)/box.width)))
  }
  seek.onpointerleave=()=>{if(!dragging)hidePreview()}
  seek.oninput=()=>{
    dragging=true
    drawTime(seek.valueAsNumber)
    showPreview(seek.valueAsNumber/current.info.duration)
    wake()
  }
  seek.onchange=()=>{
    dragging=false
    hidePreview()
    jump(seek.valueAsNumber)
  }
  seek.onpointercancel=seek.onblur=()=>{
    hidePreview()
    if(dragging){dragging=false;drawTime(position());wake()}
  }
  volume.oninput=()=>{
    video.volume=volume.valueAsNumber
    video.muted=false
    drawSound()
  }
  function mute() {
    if(!video.volume){video.volume=1;video.muted=false}
    else video.muted=!video.muted
    drawSound()
  }
  function fullView(){
    return document.fullscreenElement===screen || theater.classList.contains('window-player')
  }
  function windowPlayer(on){
    // Some phone browsers only support native video fullscreen, losing custom controls.
    theater.classList.toggle('window-player',on)
    theater.classList.toggle('inline-player',!on)
    screen.onfullscreenchange()
  }
  async function fullscreen(){
    if(theater.classList.contains('window-player'))return windowPlayer(false)
    try{
      if(document.fullscreenElement===screen)await document.exitFullscreen()
      else if(document.fullscreenEnabled)await screen.requestFullscreen()
      else if(current?.inline)windowPlayer(true)
    }catch{
      if(current?.inline && !document.fullscreenElement)windowPlayer(true)
      else note('Fullscreen isn’t available here.')
    }
  }
  screen.onfullscreenchange=()=>{
    label(control('full'),fullView()?'Exit fullscreen':'Enter fullscreen','F')
    wake()
  }
  async function pictureInPicture(){
    try{
      if(document.pictureInPictureElement===video)await document.exitPictureInPicture()
      else await video.requestPictureInPicture()
    }catch{note('Picture in picture isn’t available here.')}
  }
  function changeMode(encode){
    if(!current?.info)return
    const at=current.remote && !current.info.duration?current.start:video.ended?0:target(position())
    current.encode=encode
    load(at,!video.paused || !failure.hidden || video.ended)
  }
  const actions={
    back:()=>theater.close(),toggle,rewind:()=>jump(position()-10),forward:()=>jump(position()+10),
    mute,full:fullscreen,pip:pictureInPicture,
    settings:()=>settings(options.hidden || options.classList.contains('show-tracks')),
    languages:()=>settings(options.hidden || !options.classList.contains('show-tracks'),true),
    fit:()=>control('fit').setAttribute('aria-pressed',String(screen.classList.toggle('fill'))),
    compat:()=>changeMode(!current.encode),
    retry:()=>current.info?changeMode(current.encode):open(current.entry,current.start,current.preferred),
    fallback:()=>changeMode(true),
    next:()=>current.preferred.onNext?signal('onNext'):open(current.next,resume(current.next),{
      audioLanguage:current.info.audio?.find(row=>row.index===current.audio)?.language,
      subtitleLanguage:current.info.subtitles?.find(row=>row.index===current.subtitle)?.language
    })
  }
  let firstTap=false
  screen.onpointerdown=ev=>{
    firstTap=ev.pointerType==='touch' && screen.classList.contains('quiet')
    wake()
  }
  screen.onpointermove=ev=>{if(ev.pointerType!=='touch')wake()}
  screen.onfocusin=wake
  screen.onclick=ev=>{
    const button=ev.target.closest('button')
    wake()
    if(firstTap){firstTap=false;return}
    if(sheet.open && (ev.target===sheet || button?.hasAttribute('data-dismiss'))){settings(false);return}
    if(!options.hidden && !options.contains(ev.target) && button!==control('settings') && button!==languages){
      settings(false)
      if(!button)return
    }
    if(button){
      clearTimeout(clickTimer)
      if(button.dataset.quality!==undefined)selectQuality(Number(button.dataset.quality))
      else if(button.dataset.version||tracks.contains(button))selectTrack(button)
      else if(button.dataset.rate)setSpeed(Number(button.dataset.rate))
      else if(button.dataset.cmd==='back' || current?.info || button.dataset.cmd==='retry')actions[button.dataset.cmd]()
    }else if(ev.target===video && failure.hidden){
      clearTimeout(clickTimer)
      if(ev.detail===2)fullscreen()
      else clickTimer=setTimeout(toggle,210)
    }
  }
  document.addEventListener('keydown',ev=>{
    if(!theater.open || ev.metaKey || ev.ctrlKey || ev.altKey)return
    if(current?.inline && !screen.contains(ev.target))return
    wake()
    const key=ev.key.toLowerCase()
    if(key==='escape' && (!options.hidden || fullView())){
      ev.preventDefault()
      if(!options.hidden){
        const opener=options.classList.contains('show-tracks')?languages:control('settings')
        settings(false)
        opener.focus()
      }
      else fullscreen()
      return
    }
    if(!current?.info || !failure.hidden || !options.hidden)return
    if(ev.target.matches('input') && ['arrowleft','arrowright','arrowup','arrowdown','home','end'].includes(key))return
    if(key===' ' && ev.target.matches('button:focus-visible') && ev.target!==control('back'))return
    const command={' ':'toggle',k:'toggle',m:'mute',f:'full',j:'rewind',arrowleft:'rewind',l:'forward',arrowright:'forward'}[key]
    if(!command)return
    ev.preventDefault()
    if(!ev.repeat || ['rewind','forward'].includes(command))actions[command]()
  })
  function teardownPlayer(){
    closeSheet()
    if(theater.classList.contains('window-player'))windowPlayer(false)
    const at=playerPosition()
    if(current){
      save()
      current=null
      release()
    }
    buffering(false)
    clearTimeout(idleTimer)
    clearTimeout(noteTimer)
    if(document.fullscreenElement===screen)document.exitFullscreen().catch(()=>{})
    if(theater.open)theater.close()
    if(theater.parentNode!==document.body)document.body.append(theater)
    theater.classList.remove('inline-player')
    control('back').hidden=false
    return at
  }
  Object.assign(window,{playerPosition,teardownPlayer})
  theater.onclose=()=>{
    if(theater.open || !current)return
    const inline=current.inline
    teardownPlayer()
    if(inline)return
    // Update cards in place so closing the player keeps the viewer's search and scroll.
    if(page()==='streaming' && $('#stream-collection'))$('#stream-collection').innerHTML=streamCollection()
    if(page()==='search'){
      for(const cardEl of main.querySelectorAll('#local .card')){
        const e=item(cardEl.dataset.id)
        if(e)cardEl.outerHTML=card(e)
      }
    }else if(page()==='library')main.innerHTML=library()
    else if(page()==='home')main.innerHTML=home()
  }
  window.addEventListener('pagehide',save)
  return open
})()
