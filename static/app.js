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
const page = () => location.hash==='#services' ? 'sources' : location.hash.slice(1) || 'home'
let state, items=[], session, view=0, noticeTimer, filter='All', sort='Recent'
async function api(route,data) {
  const res=await fetch('/api/'+route,data ? {method:'POST',headers:{'Content-Type':'application/json','X-Cuehouse':state.token},body:JSON.stringify(data),keepalive:route==='progress'} : {})
  const result=await res.json().catch(()=>{throw Error('Cuehouse is unavailable. Check your connection and try again.')})
  if(!res.ok) throw Error(result.error?.message||result.error||'Refresh the page to reconnect')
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
    `<section class="hero"><div class="copy"><small>Cuehouse</small><h1>${state.scanned?'Your library is empty':'Scanning your library…'}</h1>
    <p>Movies and series will appear here when the media folders are available.</p><div class="actions"><a class="button primary" href="#search">Search and request</a><a class="button" href="#sources">Check sources</a></div></div></section>`)+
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
const requestStatus={
  waiting:['Waiting for a match','pending'], checking:['Checking files','pending'],
  review:['Needs review','warning'], failed:['Failed','warning'],
  transferring:['Transferring','positive'], ready:['Ready','positive'], cancelled:['Cancelled','quiet']
}
function requestState(r){
  if(r.state==='waiting'&&r.kind==='series')return ['Monitoring','positive']
  return Object.hasOwn(requestStatus,r.state)?requestStatus[r.state]:[r.state,'quiet']
}
function statusPill(label,tone='quiet'){
  return `<span class="status ${tone}">${esc(label)}</span>`
}
function requestLine(r){
  const [label,tone]=requestState(r)
  const canChange=['waiting','review','failed'].includes(r.state)
  const spec=[{movie:'Movie',episode:'Episode',series:'Series'}[r.kind],r.year,
    r.kind==='series'?'From season '+(r.season??1):r.kind==='episode'?'S'+r.season+' E'+r.episode:null,
    r.quality!=='any'?r.quality:null].filter(Boolean).join(' · ')
  return `<article class="request-row line" data-request-id="${esc(r.id)}" data-state="${esc(r.state)}">
    <div>
      <div class="byline">${statusPill(label,tone)}<span class="soft">${esc(date(r.updated))}</span></div>
      <h3>${esc(r.title)}</h3>
      ${spec?`<p>${esc(spec)}</p>`:''}
      ${r.release&&r.release!==r.title?`<p>${esc(r.release)}</p>`:''}
      <p class="reason ${tone}">${esc(r.message)}</p>
      ${r.nextCheck?`<p>Next check ${esc(date(r.nextCheck))}</p>`:''}
    </div>
    ${canChange?`<div class="actions">${button('Retry','retry-request',r.id)}${button('Cancel request','cancel-request',r.id,'plain')}</div>`:''}
  </article>`
}
function requestResult(r){
  const [label,tone]=requestState(r)
  return `<div class="result" data-request-id="${esc(r.id)}" data-state="${esc(r.state)}" role="status">${statusPill(label,tone)}
    <p>${esc(r.message)}</p><a class="accent" href="#queue">View queue →</a></div>`
}
// A request runs in the background. Update just its receipt, even inside an open dialog.
let polling=false
async function pollReceipts(){
  if(document.hidden || polling)return
  const receipts=document.querySelectorAll('[data-request-id][data-state="checking"]')
  if(!receipts.length)return
  polling=true
  try{
    const snapshot=await api('requests')
    for(const node of receipts){
      if(!node.isConnected)continue
      const r=snapshot.find(r=>r.id===node.dataset.requestId)
      if(!r)continue
      storeRequest(r)
      node.outerHTML=node.matches('.request-row')?requestLine(r):requestResult(r)
    }
  }catch(err){
    for(const node of receipts){
      if(node.isConnected&&!node.querySelector('[role="alert"]')){
        node.insertAdjacentHTML('beforeend',`<p class="warning" role="alert">Status unavailable. ${esc(err.message)}</p>`)
      }
    }
  }finally{polling=false}
}
setInterval(pollReceipts,2200)
function storeRequest(r){
  state.requests=[r,...state.requests.filter(x=>x.id!==r.id)]
}
const downloadNotice='<p class="hint">Choosing Request can start a download after file checks. Choose only media you have permission to download.</p>'
function releaseRow(r){
  const fields=[r.source,bytes(r.size),r.seeds==null?null:r.seeds+' seeds',r.following?'Following':null].filter(Boolean)
  const reason=r.checkable?'':r.reason||'File details missing. Choose another release.'
  return `<article class="release line">
    <div><strong>${esc(r.title)}</strong><p>${esc(fields.join(' · '))}</p>
      ${reason?`<p class="reason">${esc(reason)}</p>`:''}
    </div>
    ${r.checkable?button('Request','request',r.id,'request-button'):statusPill('Unavailable')}
  </article>`
}
function releases(rows){
  const titles=new Map()
  for(const r of rows){
    const key=r.title.toLowerCase().trim()
    if(!titles.has(key))titles.set(key,[])
    const choices=titles.get(key)
    if(!choices.some(choice=>choice.id===r.id))choices.push(r)
  }
  const groups=[...titles.values()].map(choices=>{
    choices.sort((a,b)=>Number(b.checkable)-Number(a.checkable)||b.seeds-a.seeds)
    const [first,...others]=choices
    const more=others.length?`<details class="variants"><summary>${others.length} other ${others.length===1?'source':'sources'}</summary>${others.map(releaseRow).join('')}</details>`:''
    return `<div class="release-group">${releaseRow(first)}${more}</div>`
  })
  return groups.length ? downloadNotice+groups.join('') : empty('No matching releases.')
}
function discover(){
  const followed=Object.entries(state.follows)
  return `<section><small>From your feeds</small><h1>Discover</h1>
    <div class="actions"><a href="#search" class="button primary">Search and request</a>${button('Request by title','by-title')}</div>
    <details class="panel" id="follows" ${followed.length?'open':''}><summary>Follow a season · ${followed.length}</summary>
      <p>Highlight new episodes here without downloading them.</p>
      <form id="follow"><input required name="title" placeholder="Exact series title" aria-label="Series title" maxlength="160"><label>Season<input type="number" required min="0" max="999" name="season" value="1"></label>
      <label>After E<input type="number" required min="0" max="9999" name="after" value="0"></label><button>Follow</button></form>
      ${followed.map(([id,s])=>line(s.title,'Season '+s.season+' · after episode '+s.after,button('Unfollow','unfollow',id))).join('')}
    </details></section>`+
    (followed.length?section('From your follows',releases(state.recent.filter(r=>r.following))):'')+
    section('Latest releases',state.recent.length?releases(state.recent):empty('No recent releases yet. Check your sources for feed status.'),'<a href="#sources">Feed status →</a>')
}
function sourceRow(s){
  const f=state.feeds[s.id] || {}
  const enabled=s.enabled
  const error=f.error||s.message
  const health=!enabled?['Paused','quiet']:error||f.failures?['Needs attention','warning']:f.last?['Connected','positive']:['Checking','pending']
  const details=[String(s.kind).toUpperCase(),f.last?'Last success '+date(f.last):null,
    f.count!=null?f.count+' releases':null,enabled&&f.due?'Next check '+date(f.due):null].filter(Boolean)
  return `<article class="source line">
    <div><div class="byline">${statusPill(...health)}<strong>${esc(s.name)}</strong></div><p>${esc(details.join(' · '))}</p>
    ${error?`<p class="reason warning">${esc(error)}</p>`:''}
    <p class="feedback" role="status"></p></div>
    <div class="actions">${button('Test','source-test',s.id)}
      ${enabled?button('Refresh','source-retry',s.id):''}
      ${button(enabled?'Pause':'Enable','toggle-source',s.id)}
      ${button('Replace feed','replace-source',s.id,'plain')}${button('Remove','remove-source',s.id,'plain')}
    </div>
  </article>`
}
function sources(){
  return `<section><small>Connections</small><h1>Sources</h1>
    <div class="heading"><p>Choose which feeds Cuehouse checks for releases and requests.</p>
    ${button('＋ Add source','new-source','','primary')}</div>
    <div class="panel">${state.sources.map(sourceRow).join('')||'<h2>Add your first feed</h2><p>Use an RSS, Atom or Torznab URL from your provider.</p>'}</div>
    <div class="panel">
      ${line('Media library',items.length+' videos · Last scan '+date(state.scanned),button('Rescan','scan'))}
      <div class="line"><div><strong>qBittorrent</strong><p id="client">Checking…</p></div><a href="#queue" class="accent">Open queue →</a></div>
    </div></section>`
}
function sourceForm(source){
  show(`<div class="inside"><small>Sources</small><h2>${source?'Replace a feed':'Add a feed'}</h2>
    <form class="stack" id="source-add" data-replace="${esc(source?.id)}" autocomplete="off">
      <label>Name<input name="name" value="${esc(source?.name)}" required maxlength="64" placeholder="My movies"></label>
      <label>Format<select name="kind"><option value="rss">RSS</option><option value="atom">Atom</option><option value="torznab">Torznab</option></select></label>
      <label>Feed URL<input name="url" required maxlength="4096" type="url" spellcheck="false" placeholder="https://…" autocomplete="off"></label>
      <p class="hint">Use a public HTTPS feed. For searchable RSS or Atom feeds, use {query} in the URL.</p>
      <label>API key (optional)<input type="password" name="apiKey" maxlength="1024" autocomplete="new-password"></label>
      ${source?'<p class="hint">Enter the new URL and any required key. This replaces the previous settings and enables the feed.</p>':''}
      <button class="primary">${source?'Replace and enable':'Add source'}</button>
    </form></div>`)
}
function queue(){
  return `<section><small>Requests and transfers</small><h1>Queue</h1>
    <div class="heading"><h2>Requests</h2><div class="actions"><a href="#search" class="button primary">New request</a>${button('Refresh','refresh')}</div></div>
    ${state.requests.length?'<div class="panel">'+state.requests.map(requestLine).join('')+'</div>':empty('Your requests and your agents’ requests will appear here.')}
    ${state.managed.length?'<div class="panel"><h2>Managed transfers</h2>'+state.managed.map(j=>line(j.title,j.state+' · '+bytes(j.size))).join('')+'</div>':''}
    <div class="panel"><h2>qBittorrent</h2><div id="client">Checking…</div></div></section>`
}
async function client(){
  const box=$('#client')
  try{
    const q=await api('queue')
    box.innerHTML=page()==='sources'?esc(q.state)+' · '+q.rows.length+' jobs':
      q.rows.map(j=>line(j.title,[j.state,bytes(j.size),Math.round(j.progress*100)+'%',bytes(j.speed)+'/s'].join(' · '),`<progress value="${j.progress}" max="1"></progress>`)).join('')||empty(q.state==='Connected'?'Queue is empty.':q.state)
  }catch(e){box.textContent='qBittorrent unavailable. '+e.message}
}
function search(){
  const enabled=state.sources.filter(s=>s.enabled)
  const warning=enabled.filter(s=>state.feeds[s.id]?.error||state.feeds[s.id]?.failures)
  const summary=enabled.length?enabled.length+' active '+(enabled.length===1?'source':'sources')+(warning.length?' · '+warning.length+' need attention':''):'Add a source to find releases'
  return `<section>
    <small>Library and feeds</small><h1>Search</h1>
    <form id="find" role="search">
      <input type="search" aria-label="Title" placeholder="Movie, series or episode" minlength="2" required maxlength="160" autocomplete="off">
      <button class="primary">Search</button>
    </form>
    <div class="heading"><a class="accent" href="#sources">${esc(summary)} →</a>
      ${button('Request by title','by-title')}</div>
    <p class="hint">Search for a release or request a title now and let Cuehouse watch for a match.</p>
  </section><div id="local"></div><div id="remote" aria-live="polite"></div>`
}
function local(){
  const query=$('#find input').value.trim().toLowerCase()
  const match=text=>text.toLowerCase().replace(/[._-]/g,' ').includes(query.replace(/[._-]/g,' '))
  const rows=items.filter(e=>match(e.title+' '+e.episode))
  $('#local').innerHTML=query&&rows.length?section('In your library',grid(rows)):''
  const recent=query.length>=2?state.recent.filter(r=>match(r.title)):[]
  $('#remote').innerHTML=recent.length?section('Recent matches',releases(recent.slice(0,20))):''
}
function titleForm(){
  const query=$('#find input')?.value.trim()||''
  show(`<div class="inside"><small>New request</small><h2>Request by title</h2>
    <form id="title-request" class="stack">
      <label>Exact title<input name="title" required minlength="2" maxlength="160" placeholder="Movie or series name" value="${esc(query)}"></label>
      <div class="pair">
        <label>Type<select name="kind">
          <option value="any">Any</option><option value="movie">Movie</option><option value="episode">Episode</option><option value="series">Series</option>
        </select></label>
        <label>Quality<select name="quality"><option value="any">Any</option><option>720p</option><option>1080p</option><option>2160p</option></select></label>
      </div>
      <label>Year (optional)<input name="year" type="number" min="1900" max="2099"></label>
      <div class="pair">
        <label hidden><span id="season-label">Season</span><input name="season" type="number" value="1" required min="0" max="999" disabled></label>
        <label hidden>Episode<input name="episode" type="number" required min="1" max="9999" disabled></label>
      </div>
      <p id="series-info" hidden>Requests all missing and future episodes from this season onward. This can start multiple downloads.</p>
      ${downloadNotice}
      <button class="primary">Request</button>
    </form></div>`)
  const fields=$('#title-request').elements
  fields.title.focus({preventScroll:true})
  fields.kind.onchange=()=>{
    const episode=fields.kind.value==='episode', series=fields.kind.value==='series'
    for(const [key,visible] of Object.entries({year:!episode&&!series,season:episode||series,episode})){
      fields[key].disabled=!visible
      fields[key].parentElement.hidden=!visible
    }
    $('#season-label').textContent=series?'From season':'Season'
    $('#series-info').hidden=!series
  }
}
async function refresh(){
  const current=++view
  const data=await api('home')
  if(current!==view) return
  state=data; items=data.library.sort((a,b)=>b.mtime-a.mtime)
  document.querySelectorAll('nav a,.search').forEach(a=>{
    const selected=a.hash==='#'+page()
    a.classList.toggle('active',selected)
    if(selected)a.setAttribute('aria-current','page')
    else a.removeAttribute('aria-current')
  })
  const screens={library,discover,queue,sources,search}
  main.innerHTML=Object.hasOwn(screens,page())?screens[page()]():home()
  if($('#client')) client()
  if($('#find')){
    $('#find input').oninput=local
    $('#find input').focus({preventScroll:true})
  }
  if(!state.scanned&&page()==='home') setTimeout(()=>{if(current===view)refresh().catch(fail)},2000)
}
function fail(e){notify(e.message||'Please try again')}
window.onhashchange=()=>{modal.close();scrollTo(0,0);refresh().catch(fail)}
window.addEventListener('keydown',event=>{
  if(event.key!=='/'||event.altKey||event.ctrlKey||event.metaKey||modal.open||event.target.matches('input,select,textarea'))return
  event.preventDefault()
  if($('#find'))$('#find input').focus()
  else location.hash='search'
})
setInterval(()=>{if(!document.hidden&&!modal.open&&page()==='queue'&&!main.querySelector('button:disabled'))refresh().catch(fail)},15000)
document.onsubmit=async ev=>{
  ev.preventDefault()
  const form=ev.target
  const submit=form.querySelector('button')
  if(submit.disabled)return
  submit.disabled=true
  const original=submit.textContent
  const data=Object.fromEntries(new FormData(form))
  const query=form.id==='find'?form.querySelector('input').value.trim():null
  const box=$('#remote')
  if(modal.open)$('.message').textContent=''
  try{
    if(form.id==='find'){
      if(query.length<2)throw Error('Enter at least two characters.')
      submit.textContent='Searching…'
      box.innerHTML=section('Searching your sources…','')
      const rows=await api('search',{query})
      if(form.querySelector('input').value.trim()===query){
        const none=empty('No releases matched. Request the title to keep looking as new items arrive.')
        box.innerHTML=section('Search results',rows.length?releases(rows):none+button('Request by title','by-title'))
      }
    }else if(form.id==='title-request'){
      const body={title:data.title.trim(),kind:data.kind,quality:data.quality}
      for(const name of ['year','season','episode'])if(data[name])body[name]=Number(data[name])
      submit.textContent='Requesting…'
      const result=await api('request',body)
      storeRequest(result)
      if(form.isConnected)show(`<div class="inside"><small>Request</small><h2>${esc(result.title)}</h2>${requestResult(result)}</div>`)
      else notify(result.message||'Check Queue for your request.')
    }else if(form.id==='source-add'){
      submit.textContent='Adding…'
      if(!data.apiKey)delete data.apiKey
      if(form.dataset.replace)await api('source_edit',{...data,id:form.dataset.replace,enabled:true,apiKey:data.apiKey||''})
      else await api('source_add',data)
      if(form.isConnected)modal.close()
      await refresh()
    }else if(form.id==='follow'){
      await api('follow',data)
      await refresh()
    }
  }catch(e){
    if(form.id==='find'&&box&&form.querySelector('input').value.trim()===query){
      box.innerHTML=section('Search unavailable',empty(e.message),'<a href="#sources">Check sources →</a>')
    }else if(form.id!=='find')fail(e)
  }finally{submit.disabled=false;submit.textContent=original}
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
        $('#follows').open=true
        const form=$('#follow').elements, match=/S(\d+)E(\d+)/i.exec(e.episode)
        form.title.value=e.title;form.season.value=Number(match?.[1]||1);form.after.value=Number(match?.[2]||0)
        form.title.focus();break
      }
      case 'by-title': titleForm(); break
      case 'request': {
        b.textContent='Requesting…'
        b.parentElement.querySelector('.result')?.remove()
        try{
          const r=await api('request',{offerId:id})
          storeRequest(r)
          if(b.isConnected)b.outerHTML=requestResult(r)
          else notify(r.message||'Check Queue for your request.')
        }catch(err){
          b.textContent='Request'
          if(b.isConnected)b.insertAdjacentHTML('afterend',`<p class="result warning" role="alert">${esc(err.message)}</p>`)
          else fail(err)
        }
        break
      }
      case 'cancel-request': case 'retry-request': {
        const r=await api(action==='cancel-request'?'cancel_request':'retry_request',{id})
        storeRequest(r)
        if(b.isConnected)b.closest('article').outerHTML=requestLine(r)
        break
      }
      case 'new-source': sourceForm();break
      case 'replace-source': sourceForm(state.sources.find(s=>s.id===id));break
      case 'source-test': {
        const feedback=b.closest('.source').querySelector('.feedback')
        feedback.textContent='Testing feed…'
        try{
          const result=await api('source_test',{id})
          feedback.textContent=`Connected · ${result.count} releases`
        }catch(err){feedback.textContent=err.message}
        break
      }
      case 'toggle-source': {
        const source=state.sources.find(s=>String(s.id)===id)
        await api('source_edit',{id,enabled:!source.enabled})
        await refresh()
        break
      }
      case 'remove-source': {
        const source=state.sources.find(s=>String(s.id)===id)
        show(`<div class="inside"><small>Sources</small><h2>Remove ${esc(source.name)}?</h2>
          <p>New searches and requests will stop checking this feed.</p>
          <div class="actions">${button('Remove source','confirm-remove',id,'primary')}${button('Keep source','close')}</div></div>`)
        break
      }
      case 'confirm-remove':
        await api('source_remove',{id})
        modal.close();await refresh();break
      case 'source-retry': case 'scan': case 'unfollow':
        await api(action==='source-retry'?'retry':action,{id})
        if(action!=='unfollow'){notify('Refresh requested');setTimeout(()=>{if(!modal.open&&b.isConnected)refresh().catch(fail)},2200)}
        else await refresh()
        break
      case 'refresh': await refresh();break
    }
  }catch(error){fail(error)}
  finally{b.disabled=false}
}
refresh().catch(fail)
