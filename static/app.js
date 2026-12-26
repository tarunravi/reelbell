'use strict'
const $ = s => document.querySelector(s)
const main = $('main'), modal = $('dialog')
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]))
const bytes = n => !n ? '—' : n >= 1073741824 ? (n/1073741824).toFixed(2)+' GB' : (n/1048576).toFixed(1)+' MB'
const time = n => [Math.floor(n/3600), Math.floor(n/60)%60, Math.floor(n)%60].map(i=>String(i).padStart(2,'0')).join(':')
const date = n => n ? new Date(n*1000).toLocaleString() : 'Never'
const empty = s => '<p class="empty">'+esc(s)+'</p>'
const button = (text,action,id='',cls='') => `<button class="${cls}" data-action="${action}" data-id="${esc(id)}">${esc(text)}</button>`
const section = (name,body,link='') => `<section><div class="heading"><h2>${esc(name)}</h2>${link}</div>${body}</section>`
const line = (title,subtitle,action='') => `<div class="line"><div><strong>${esc(title)}</strong><p>${esc(subtitle)}</p></div>${action}</div>`
const page = () => location.hash.slice(1) || 'home'
let state, items=[], session, view=0, noticeTimer, filter='All', sort='Recent'
async function api(route,data) {
  const res=await fetch('/api/'+route,data ? {method:'POST',headers:{'Content-Type':'application/json','X-Reelbell':state.token},body:JSON.stringify(data),keepalive:route==='progress'} : {})
  const result=await res.json()
  if(!res.ok) throw Error(result.error||'Refresh the page to reconnect')
  return result
}
function notify(message) {
  if(modal.open){ $('.message').textContent=message; return }
  const box=$('#notice')
  box.textContent=message; box.hidden=false
  clearTimeout(noticeTimer); noticeTimer=setTimeout(()=>box.hidden=true,4800)
}
function show(html,player=false){
  modal.className=player?'player':''
  modal.innerHTML=button('×','close','','close')+'<div id="content">'+html+'</div><p role="alert" class="message"></p>'
  $('.close').ariaLabel='Close'
  if(!modal.open) modal.showModal()
  modal.scrollTop=0
}
const item = id => items.find(e=>e.id===id)
const historyFor = e => state.history[e.id] || {}
const resume = e => !historyFor(e).done && historyFor(e).position || 0
const meta = e => [e.kind,e.year,e.episode,...(e.genres||[])].filter(Boolean).join(' · ')
const image = (e,wide=false) => `<img alt="" src="/image/${e.id}${wide?'?wide':''}" ${wide?'':'loading="lazy"'}>`
document.addEventListener('error',ev=>{if(ev.target.tagName==='IMG')ev.target.remove()},true)
function card(e){
  const h=historyFor(e)
  return `<button class="card" data-action="detail" data-id="${e.id}">
    <span class="poster"><b>${esc(e.title)}</b>${image(e)}${h.done?'<i>✓ Watched</i>':e.episode?'<i>'+esc(e.episode)+'</i>':''}
    ${resume(e)?`<progress value="${h.position}" max="${h.duration}"></progress>`:''}</span>
    <strong>${esc(e.title)}</strong><span class="soft">${esc(resume(e)?time(h.duration-h.position)+' left':[e.episode||e.kind,e.year].filter(Boolean).join(' · '))}</span></button>`
}
const grid = rows => '<div class="grid">'+rows.map(card).join('')+'</div>'
const rail = (title,rows) => rows.length ? section(title,'<div class="rail">'+rows.slice(0,24).map(card).join('')+'</div>','<a href="#library">View all →</a>') : ''
const playButton = e => button(resume(e)?'▶  Resume '+time(resume(e)):'▶  Play','play',e.id,'primary')
function unique(rows){
  const seen=new Set()
  return rows.filter(e=>{
    if(e.kind!=='Series')return true
    if(seen.has(e.title))return false
    seen.add(e.title);return true
  })
}
function home(){
  const watching=items.filter(resume).sort((a,b)=>historyFor(b).updated-historyFor(a).updated)
  const picks=unique(items.filter(e=>!historyFor(e).done))
  const e=watching[0]||picks[0]||items[0]
  const alerts=state.recent.filter(r=>r.following)
  return (e?`<section class="hero">${image(e,true)}<div class="copy"><small>${watching.length?'Continue watching':'Now in your library'}</small>
    <h1>${esc(e.title)}</h1><strong>${esc(meta(e))}</strong><p>${esc(e.overview)}</p>
    <div class="actions">${playButton(e)}${button(e.kind==='Series'?'Episodes & details':'More info','detail',e.id)}</div></div></section>`:
    `<section class="hero"><div class="copy"><small>Reelbell</small><h1>${state.scanned?'Your library is empty':'Scanning your library…'}</h1>
    <p>Movies and series will appear here when the media folders are available.</p><div class="actions"><a class="button primary" href="#discover">Discover releases</a><a class="button" href="#services">Check services</a></div></div></section>`)+
    rail('Continue watching',watching)+(alerts.length?section('From your follows',releases(alerts.slice(0,3)),'<a href="#discover">All releases →</a>'):'')+
    rail('My list',items.filter(e=>state.saved[e.id]).sort((a,b)=>state.saved[b.id]-state.saved[a.id]))+rail('Recently added',unique(items))+rail('Movies',items.filter(e=>e.kind==='Movie'))+
    rail('Series',unique(items.filter(e=>e.kind==='Series')))+rail('Watch again',items.filter(e=>historyFor(e).done))
}
function library(){
  let rows=items.filter(e=>filter==='All'||e.kind===filter||(filter==='My list'&&state.saved[e.id])||(filter==='Watched'&&historyFor(e).done))
  if(sort==='Title') rows.sort((a,b)=>(a.title+a.episode).localeCompare(b.title+b.episode,undefined,{numeric:true}))
  return `<section><small>${rows.length} videos</small><h1>Library</h1><div class="actions">${['All','Movie','Series','My list','Watched'].map(f=>button(f==='Movie'?'Movies':f,'filter',f,filter===f?'active':'')).join('')}
    ${button(sort==='Recent'?'Recently added ↓':'Title A–Z','sort')}${button('Rescan','scan')}</div>
    ${rows.length?grid(rows):empty('No videos here yet.')}</section>`
}
function detail(e){
  const series=e.kind==='Series'
  const episodes=series?items.filter(r=>r.kind===e.kind&&r.title===e.title).sort((a,b)=>a.episode.localeCompare(b.episode,undefined,{numeric:true})):[]
  show(`<div class="banner">${image(e,true)}</div><div class="inside"><small>${esc(meta(e))}</small><h1>${esc(e.title)}</h1><p>${esc(e.overview)}</p>
    <div class="actions">${playButton(e)}${resume(e)?button('Start over','restart',e.id):''}${button(state.saved[e.id]?'✓ In my list':'+ My list','save',e.id)}${button(historyFor(e).done?'Mark unwatched':'Mark watched','mark',e.id)}${series?button('Follow season','prefill',e.id):''}</div>
    ${episodes.map(r=>line(r.episode||r.title,historyFor(r).done?'Watched':bytes(r.size),playButton(r))).join('')}</div>`)
}
function releases(rows){
  const seen=new Set()
  return rows.filter(r=>!seen.has(r.id)&&seen.add(r.id)).map(r=>line(r.title,
    [r.source,bytes(r.size),r.seeds+' seeds',r.following?'Following':''].filter(Boolean).join(' · '),
    r.checkable?button('Check release','check',r.id):'<span class="soft">Metadata unavailable</span>')).join('')||empty('No matching releases.')
}
function discover(){
  const followed=Object.entries(state.follows)
  return `<section><small>Configured sources</small><h1>Discover</h1><a href="#search" class="button">Search releases →</a>
    <div class="panel"><h2>Follow a season</h2><p>See matching recent releases after the episode you enter. Following never starts a download.</p>
    <form id="follow"><input required name="title" placeholder="Exact series title" aria-label="Series title"><label>Season<input type="number" required min="0" max="999" name="season" value="1"></label>
    <label>After E<input type="number" required min="0" max="9999" name="after" value="0"></label><button class="primary">Follow</button></form>
    ${followed.map(([id,s])=>line(s.title,'Season '+s.season+' · after episode '+s.after,button('Unfollow','unfollow',id))).join('')}</div></section>`+
    (followed.length?section('From your follows',releases(state.recent.filter(r=>r.following))):'')+
    section('Recent releases',state.recent.length?releases(state.recent):empty('No recent releases yet. Check Services for feed status.'),'<a href="#services">Feed status →</a>')
}
function feedStatus([id,f]){
  const last='Last success '+date(f.last)+' · '
  if(f.pausedUntil) return line(f.source,last+'Paused by Prowlarr · Automatic retry '+date(f.pausedUntil))
  return line(f.source,last+(f.due?'Next check '+date(f.due):'On hold')+(f.failures?' · '+f.failures+' failed':''),button('Retry','retry',id))
}
function services(){
  return `<section><small>Connections</small><h1>Services</h1>${line('Media library',items.length+' videos · scanned '+date(state.scanned),button('Rescan','scan'))}
    ${Object.entries(state.services).map(([name,s])=>`<div class="panel"><h2>${{RADARR:'Radarr',SONARR:'Sonarr',PROWLARR:'Prowlarr'}[name]}</h2><p>${esc([s.state,s.version,s.count!=null?s.count+(name==='PROWLARR'?' sources':' titles'):''].filter(Boolean).join(' · '))}</p>
    ${s.profiles?'<p>Quality profiles · '+esc(s.profiles.join(', '))+'</p>':''}
    ${(s.indexers||[]).map(i=>line(i.name,'RSS '+(i.rss?'on':'off')+' · interactive search '+(i.search?'on':'off'))).join('')}
    ${name!=='PROWLARR'?button('View catalog','catalog',name):Object.entries(state.feeds).map(feedStatus).join('')}</div>`).join('')}
    <div class="panel"><h2>qBittorrent</h2><p id="client">Checking…</p><a href="#queue" class="accent">Open queue →</a></div></section>`
}
function queue(){
  return `<section><small>Transfers</small><h1>Queue</h1>
    ${state.managed.length?'<h2>Reelbell</h2>'+state.managed.map(j=>line(j.title,j.state+' · '+bytes(j.size))).join(''):''}
    <div class="panel"><div class="heading"><h2>qBittorrent</h2>${button('Refresh','refresh')}</div><div id="client">Checking…</div></div></section>`
}
async function client(){
  const box=$('#client')
  try{
    const q=await api('queue')
    box.innerHTML=page()==='services'?esc(q.state)+' · '+q.rows.length+' jobs':
      q.rows.map(j=>line(j.title,[j.state,bytes(j.size),Math.round(j.progress*100)+'%',bytes(j.speed)+'/s'].join(' · '),`<progress value="${j.progress}" max="1"></progress>`)).join('')||empty(q.state==='Connected'?'Queue is empty.':q.state)
  }catch{box.textContent='Client unavailable'}
}
function search(){
  return '<section><h1>Search</h1><form id="find"><input type="search" aria-label="Title" placeholder="Movie or series title" minlength="2" required maxlength="120"><button class="primary">Search sources</button></form><p>Type to filter your library. Submit to search configured torrent sources.</p></section><div id="local"></div><div id="remote"></div>'
}
function local(){
  const q=$('#find input').value.trim().toLowerCase()
  $('#remote').innerHTML=''
  const rows=items.filter(e=>(e.title+' '+e.episode).toLowerCase().includes(q))
  $('#local').innerHTML=q?section('In your library',rows.length?grid(rows):empty('No local matches.')):''
}
async function refresh(){
  const current=++view
  const data=await api('home')
  if(current!==view) return
  state=data; items=data.library.sort((a,b)=>b.mtime-a.mtime)
  document.querySelectorAll('nav a,.search').forEach(a=>a.classList.toggle('active',a.hash==='#'+page()))
  const screens={library,discover,queue,services,search}
  main.innerHTML=Object.hasOwn(screens,page())?screens[page()]():home()
  if($('#client')) client()
  if($('#find')){ $('#find input').oninput=local; $('#find input').focus() }
  if(!state.scanned&&page()==='home') setTimeout(()=>{if(current===view)refresh().catch(fail)},2000)
}
function fail(e){notify(e.message||'Please try again')}
window.onhashchange=()=>{modal.close();scrollTo(0,0);refresh().catch(fail)}
setInterval(()=>{if(!document.hidden&&!modal.open&&page()==='queue')refresh().catch(fail)},15000)
document.onsubmit=async ev=>{
  ev.preventDefault()
  const form=ev.target
  const submit=form.querySelector('button')
  submit.disabled=true
  try{
    if(form.id==='find'){
      const query=$('#find input').value.trim()
      const box=$('#remote')
      box.innerHTML=section('Configured sources','Searching…')
      const rows=await api('search',{query})
      if(form.querySelector('input').value.trim()===query) box.innerHTML=section('Configured sources',releases(rows))
    }else{
      await api('follow',Object.fromEntries(new FormData(form))); await refresh()
    }
  }catch(e){if($('#remote'))$('#remote').innerHTML=section('Configured sources',empty(e.message));else fail(e)}
  finally{submit.disabled=false}
}
function save(done=false){
  if(!session) return
  const {e,video,offset,duration}=session
  const position=Math.min(duration,offset+video.currentTime)
  if(!position&&!done)return
  const record={position,duration,done,updated:Date.now()/1000}
  state.history[e.id]=record
  api('progress',{id:e.id,...record}).catch(fail)
}
function play(e,info,start=0,encode=false){
  const direct=info.direct&&!encode
  const duration=info.duration
  show(`<video controls playsinline></video><div class="inside">
    <strong>${esc(e.title+' '+e.episode)}</strong><p>${direct?'Direct play':info.copy&&!encode?'Remux · AAC audio':'Compatible stream'} · <span id="elapsed">${time(start)}</span> / ${time(duration)}</p>
    <input aria-label="Seek" type="range" min="0" max="${Math.max(0,duration-.15)}" step=".1" value="${start}">
    ${encode?'':button('Try compatibility mode','encode',e.id)}</div>`,true)
  const video=$('video'), seek=$('.player input')
  let last=Date.now()
  session={e,video,offset:direct?0:start,duration,info}
  video.onerror=()=>notify('Playback failed. Try compatibility mode or check the source.')
  video.onended=()=>save(true)
  video.onpause=()=>{if(!video.ended)save()}
  video.ontimeupdate=()=>{
    if(session?.video!==video)return
    const position=video.currentTime+session.offset
    $('#elapsed').textContent=time(position)
    if(!seek.matches(':active')) seek.value=position
    if(Date.now()-last>10000&&!video.ended){last=Date.now();save()}
  }
  seek.onchange=()=>{
    if(direct)video.currentTime=Number(seek.value)
    else {const pos=Number(seek.value);stop();play(e,info,pos,encode)}
  }
  video.src=direct?'/play/'+e.id:'/stream/'+e.id+'?start='+start+(encode?'&encode=1':'')
  if(direct&&start)video.onloadedmetadata=()=>video.currentTime=start
  video.play().catch(()=>{})
}
function stop(){
  if(!session)return
  const v=session.video
  if(!v.ended)save()
  session=null
  v.onpause=v.onerror=v.onended=v.ontimeupdate=null
  v.pause();v.removeAttribute('src');v.load()
}
modal.onclose=()=>{
  if(session){stop(); if(page()!=='search')refresh().catch(fail)}
  modal.innerHTML=''
}
window.addEventListener('pagehide',()=>{if(session&&!session.video.ended)save()})
document.onclick=async ev=>{
  const b=ev.target.closest('[data-action]')
  if(!b)return
  const {action,id}=b.dataset, e=item(id)
  b.disabled=true
  try{
    switch(action){
      case 'close': modal.close();break
      case 'filter': filter=id; main.innerHTML=library();break
      case 'sort': sort=sort==='Title'?'Recent':'Title';main.innerHTML=library();break
      case 'detail': detail(e);break
      case 'play': case 'restart': {
        const info=await api('probe/'+id)
        if(b.isConnected)play(e,info,action==='restart'?0:resume(e))
        break
      }
      case 'encode': {
        const {info,offset,video}=session, position=video.currentTime+offset
        stop();play(e,info,position,true);break
      }
      case 'save': {
        const saved=!state.saved[id]
        await api('save',{id,saved})
        state.saved[id]=saved?Date.now()/1000:null
        b.textContent=saved?'✓ In my list':'+ My list'
        if(page()==='home'||page()==='library')main.innerHTML=page()==='home'?home():library()
        break
      }
      case 'mark': {
        const record={position:0,duration:0,done:!historyFor(e).done}
        await api('progress',{id,...record})
        state.history[id]=record
        modal.close()
        if(page()==='search')local();else await refresh()
        break
      }
      case 'prefill': {
        modal.close()
        history.replaceState(null,'','#discover');await refresh()
        const form=$('#follow').elements, match=/S(\d+)E(\d+)/i.exec(e.episode)
        form.title.value=e.title;form.season.value=Number(match?.[1]||1);form.after.value=Number(match?.[2]||0)
        form.title.focus();break
      }
      case 'catalog': {
        const rows=(await api('catalog'))[id]||[]
        show('<div class="inside"><h2>Catalog</h2>'+ (rows.map(t=>line(t.title,[t.year,t.monitored?'Monitored':'Unmonitored',t.available?'On disk':'Missing'].join(' · '))).join('')||empty('Catalog unavailable.'))+'</div>')
        break
      }
      case 'check': {
        b.textContent='Checking…'
        const r=await api('check',{id})
        if(b.isConnected)show(`<div class="inside"><small>One ${esc(r.format)} · ${bytes(r.size)}</small><h2>${esc(r.title)}</h2>
          <p>${esc(r.source)} · File list checked. The contents are still unverified.</p>
          <p>Confirm to submit this release stopped. Reelbell starts it only if the client matches the approved file. Choose only content you have permission to download.</p>
          <div class="actions">${button('Confirm download','confirm',r.ticket,'primary')}${button('Cancel','close')}</div></div>`)
        break
      }
      case 'confirm':
        await api('confirm',{ticket:id});modal.close();location.hash='queue';break
      case 'retry': case 'scan': case 'unfollow':
        await api(action,{id})
        if(action!=='unfollow'){notify('Refresh requested');setTimeout(()=>refresh().catch(fail),2200)}
        else await refresh()
        break
      case 'refresh': await refresh();break
    }
  }catch(error){fail(error)}
  finally{b.disabled=false;if(action==='check')b.textContent='Check release'}
}
refresh().catch(fail)
