'use strict'

// The dialog owns navigation. Fullscreen belongs to its child so the controls stay over the film.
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
  function drawTracks(){
    const audio=current.info.audio||[], subs=current.info.subtitles||[]
    languages.hidden=audio.length<2 && !subs.length
    languages.classList.toggle('captioned',current.subtitle!=null)
    tracks.replaceChildren()
    if(languages.hidden)return
    function group(name,key,list){
      const box=document.createElement('div'), title=document.createElement('strong')
      box.setAttribute('role','group')
      box.setAttribute('aria-label',name)
      title.textContent=name
      box.append(title)
      for(const row of list){
        const button=document.createElement('button')
        button.textContent=row.label
        button.dataset[key]=row.index??'off'
        button.setAttribute('aria-pressed',String(current[key]===row.index))
        box.append(button)
      }
      tracks.append(box)
    }
    if(audio.length)group('Audio','audio',audio)
    if(subs.length)group('Subtitles','subtitle',[{index:null,label:'Off'},...subs])
  }
  function showSubtitles(){
    for(const old of video.querySelectorAll('track')){
      old.track.mode='disabled'
      old.remove()
    }
    syncSubtitles()
  }
  function syncSubtitles(){
    if(current.subtitle==null)return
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
  function selectTrack(button){
    if(button.dataset.audio!==undefined){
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
  function settings(show, sound=false) {
    if(!show && options.contains(document.activeElement))screen.focus({preventScroll:true})
    options.hidden = !show
    options.classList.toggle('show-tracks',show && sound)
    control('settings').setAttribute('aria-expanded',String(show && !sound))
    languages.setAttribute('aria-expanded',String(show && sound))
    if(show){
      hidePreview()
      options.scrollTop=0
      if(sound)tracks.querySelector('[aria-pressed=true]')?.focus({preventScroll:true})
    }
    wake()
  }
  function error(message) {
    buffering(false)
    settings(false)
    failure.hidden = false
    failure.querySelector('p').textContent = message
    control('fallback').hidden = !current.info || current.encode || current.remote
    screen.classList.add('failed')
    wake()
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
    clearTimeout(seekTimer)
    clearTimeout(clickTimer)
    dragging=false
    hidePreview()
    // Detach the old listeners before cancelling a pending seek or play().
    events.abort()
    events=new AbortController()
    const old=video
    video=document.createElement('video')
    video.playsInline=true
    video.ariaLabel='Video'
    video.muted=old.muted
    video.volume=old.volume
    old.replaceWith(video)
    old.pause()
    old.removeAttribute('src')
    old.load()
  }
  async function play() {
    const source=video
    try{await source.play()}
    catch(e){
      if(source!==video || e.name==='AbortError')return
      if(e.name==='NotAllowedError'){buffering(false);drawTransport()}
      else if(current.remote)error('The stream couldn’t start. Check the VPN and use a direct MP4 link with seeking enabled.')
      else error('This video didn’t start. Try again or check the file in your library.')
    }
  }

  // Fragmented streams have their own clock. A nonzero start needs accurate decoding
  // because copying a GOP can rewind the picture to the preceding keyframe.
  function load(at, autoplay) {
    release()
    const {entry,info,encode}=current
    const direct=info.direct && !encode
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
      if(current.remote){
        if(!Number.isFinite(video.duration) || video.duration<=0 || video.duration>604800){
          video.pause()
          error('This link needs a seekable MP4 file.')
          return
        }
        info.duration=video.duration
        seek.max=info.duration
        seek.disabled=false
        find('.total').textContent=stamp(info.duration)
        at=at>=info.duration?0:target(at)
      }
      if(direct && at)video.currentTime=at
      video.playbackRate=speed
      current.pending=null
    })
    listen('loadeddata',()=>{
      current.started=true
      lastWrite=Date.now()
      if(video.paused)buffering(false)
      if(!dragging)drawTime(position())
    })
    listen('canplay',()=>buffering(false))
    listen('waiting',()=>buffering(true))
    listen('playing',()=>{buffering(false);drawTransport()})
    listen('play',drawTransport)
    listen('volumechange',drawSound)
    listen('pause',()=>{
      buffering(false)
      drawTransport()
      if(!video.ended)save()
    })
    listen('ended',()=>{
      drawTransport()
      if(position()<info.duration-1){
        save()
        error('The stream ended early. Try again from your last position.')
      }else{
        drawTime(info.duration)
        save()
      }
    })
    listen('error',()=>error(current.remote?'The stream couldn’t start. Check the VPN and use a direct MP4 link with seeking enabled.':'The video couldn’t load. Check the connection or try again.'))
    listen('timeupdate',()=>{
      if(!dragging)syncSubtitles()
      if(!dragging)drawTime(position())
      if(Date.now()-lastWrite>10000)save()
    })
    listen('seeked',()=>{if(video.paused)save()})
    listen('progress',()=>{if(!dragging)drawTime(position())})
    const params='?start='+at+(encode||at>0?'&encode=1':'')+(current.audio==null?'':'&audio='+current.audio)
    video.src=current.remote?'/watch/'+entry.id:direct?'/play/'+entry.id:'/stream/'+entry.id+params
    if(current.subtitle!=null)showSubtitles()
    if(autoplay)play()
  }
  async function open(entry, start, preferred={}) {
    if(current){save();release()}
    modal.close()
    const session=current={entry,start,encode:false,remote:entry.kind==='Stream'}
    const episode=/^S(\d+)E(\d+)$/i.exec(entry.episode)
    const subtitle=episode?'Season '+Number(episode[1])+'  ·  Episode '+Number(episode[2]):[entry.kind,entry.year].filter(Boolean).join('  ·  ')
    find('.playing-title small').textContent=session.remote?'Streaming · VPN':subtitle
    find('#now-playing').textContent=entry.title
    const next=episode && items.find(row=>{
      if(row.title!==entry.title || row.kind!==entry.kind || row.year!==entry.year)return false
      const match=/^S(\d+)E(\d+)$/i.exec(row.episode)
      return match && Number(match[1])===Number(episode[1]) && Number(match[2])===Number(episode[2])+1
    })
    session.next=next
    languages.hidden=true
    control('next').hidden=!next
    if(next){
      label(control('next'),'Next episode · '+next.episode)
      control('next').querySelector('span').textContent='Next episode'
    }
    control('pip').hidden=!document.pictureInPictureEnabled || !video.requestPictureInPicture
    control('full').hidden=!document.fullscreenEnabled
    find('.feedback-note').hidden=failure.hidden=true
    screen.className='screen paused'
    control('fit').setAttribute('aria-pressed','false')
    find('#elapsed').textContent=find('.total').textContent='–:––'
    seek.disabled=true
    seek.parentNode.style.setProperty('--progress','0%')
    seek.parentNode.style.setProperty('--buffer','0%')
    buffering(true)
    settings(false)
    if(!theater.open)theater.showModal()
    screen.focus({preventScroll:true})
    try{
      if(session.remote){
        session.info={direct:true,duration:0}
        load(start,true)
        return
      }
      const info=await api('probe/'+entry.id)
      if(current!==session || !theater.open)return
      if(!Number.isFinite(info.duration)||info.duration<=0)throw Error('No duration')
      session.info=info
      const pick=(rows,index,language)=>rows?.find(row=>row.index===index ||
        (language && language!=='und' && row.language===language))?.index
      session.audio=pick(info.audio,preferred.audio,preferred.audioLanguage)??info.defaultAudio
      session.subtitle=pick(info.subtitles,preferred.subtitle,preferred.subtitleLanguage)??null
      load(start>=info.duration?0:target(start),true)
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
  async function fullscreen(){
    if(!document.fullscreenEnabled)return
    try{
      if(document.fullscreenElement===screen)await document.exitFullscreen()
      else await screen.requestFullscreen()
    }catch{note('Fullscreen isn’t available here.')}
  }
  screen.onfullscreenchange=()=>{
    label(control('full'),document.fullscreenElement===screen?'Exit fullscreen':'Enter fullscreen','F')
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
    retry:()=>current.info?changeMode(current.encode):open(current.entry,current.start),
    fallback:()=>changeMode(true),
    next:()=>open(current.next,resume(current.next),{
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
    if(!options.hidden && !options.contains(ev.target) && button!==control('settings') && button!==languages){
      settings(false)
      if(!button)return
    }
    if(button){
      clearTimeout(clickTimer)
      if(tracks.contains(button))selectTrack(button)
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
    wake()
    const key=ev.key.toLowerCase()
    if(key==='escape' && (!options.hidden || document.fullscreenElement===screen)){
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
  theater.onclose=()=>{
    if(theater.open)return
    save()
    current=null
    release()
    buffering(false)
    clearTimeout(idleTimer)
    clearTimeout(noteTimer)
    if(document.fullscreenElement===screen)document.exitFullscreen().catch(()=>{})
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
