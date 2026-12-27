'use strict'
const $ = s => document.querySelector(s)
const main = $('main'), modal = $('dialog'), theater = $('#theater')
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]))
const bytes = n => !n ? '—' : n >= 1073741824 ? (n/1073741824).toFixed(2)+' GB' : (n/1048576).toFixed(1)+' MB'
const time = n => [Math.floor(n/3600), Math.floor(n/60)%60, Math.floor(n)%60].map(i=>String(i).padStart(2,'0')).join(':')
const date = n => n ? new Date(n*1000).toLocaleString() : 'Never'
const empty = s => '<p class="empty">'+esc(s)+'</p>'
const button = (text,action,id='',cls='') => `<button class="${cls}" data-action="${action}" data-id="${esc(id)}">${esc(text)}</button>`
const section = (name,body,link='') => `<section><div class="heading"><h2>${esc(name)}</h2>${link}</div>${body}</section>`
const line = (title,subtitle,action='') => `<div class="line"><div><strong>${esc(title)}</strong><p>${esc(subtitle)}</p></div>${action}</div>`
const page = () => location.hash==='#services' ? 'sources' : location.hash.slice(1).split('?')[0] || 'home'
let state, items=[], view=0, noticeTimer, filter='All', sort='Recent'
function sessionExpired(){
  let dialog=$('#sign-in')
  if(!dialog){
    dialog=document.createElement('dialog')
    dialog.id='sign-in'
    dialog.setAttribute('aria-labelledby','sign-in-title')
    dialog.innerHTML='<div class="inside"><h2 id="sign-in-title">Sign in again</h2><p>Your session ended. Sign in to reconnect to your library.</p><div class="actions"><button class="primary">Sign in</button><button>Later</button></div></div>'
    dialog.querySelector('.primary').onclick=()=>location.reload()
    dialog.querySelector('button:last-child').onclick=()=>dialog.close()
    document.body.append(dialog)
  }
  if(!dialog.open)dialog.showModal()
}

async function api(route,data) {
  // An expired Access session redirects to sign-in. Only a user-initiated
  // page load should follow it. Never forward a JSON action to another origin.
  const init=data ? {method:'POST',headers:{'Content-Type':'application/json','X-Cuehouse':state.token},
    body:JSON.stringify(data),keepalive:route==='progress'} : {}
  const res=await fetch('/api/'+route,{...init,redirect:'manual'})
  if(res.type==='opaqueredirect'||res.status===401||(res.status===403&&res.headers.get('content-type')?.startsWith('text/html'))){
    sessionExpired()
    throw Error('Sign in to reconnect.')
  }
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
function show(html){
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
const playButton = e => button(resume(e)?'▶  Resume '+time(resume(e)):'▶  Play','play',e.id,'primary')
function unique(rows){
  const seen=new Set()
  return rows.filter(e=>{
    if(e.kind!=='Series')return true
    if(seen.has(e.title))return false
    seen.add(e.title);return true
  })
}
function library(){
  let rows=items.filter(e=>filter==='All'||e.kind===filter||(filter==='My list'&&state.saved[e.id])||(filter==='Watched'&&historyFor(e).done))
  if(sort==='Title') rows.sort((a,b)=>(a.title+a.episode).localeCompare(b.title+b.episode,undefined,{numeric:true}))
  const saved=savedShelf()
  const count=rows.length+savedTitles().length
  return `<section class="collection"><h1>Library <span>${count}</span></h1><div class="actions">${['All','Movie','Series','My list','Watched'].map(f=>button(f==='Movie'?'Movies':f,'filter',f,filter===f?'active':'')).join('')}
    ${button(sort==='Recent'?'Recently added ↓':'Title A–Z','sort')}${button('Rescan','scan')}<a class="button" href="#books">Audiobooks →</a></div>
    ${saved}${saved&&rows.length?'<h2>On this server</h2>':''}${rows.length?grid(rows):saved?'':empty('No videos here yet.')}</section>`
}
function detail(e){
  const series=e.kind==='Series'
  if(series){location.hash='title?library='+encodeURIComponent(e.id);return}
  show(`<div class="banner">${image(e,true)}</div><div class="inside"><small>${esc(meta(e))}</small><h1>${esc(e.title)}</h1><p>${esc(e.overview)}</p>
    <div class="actions">${playButton(e)}${resume(e)?button('Start over','restart',e.id):''}${button(state.saved[e.id]?'✓ In my list':'+ My list','save',e.id)}${button(historyFor(e).done?'Mark unwatched':'Mark watched','mark',e.id)}</div></div>`)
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
function requestResult(r){
  const [label,tone]=requestState(r)
  return `<div class="result" data-request-id="${esc(r.id)}" data-state="${esc(r.state)}" role="status">${statusPill(label,tone)}
    <p>${esc(r.message)}</p><a class="accent" href="#queue">View queue →</a></div>`
}
// A request runs in the background. Update just its receipt, even inside an open dialog.
let polling=false
async function pollReceipts(){
  if(document.hidden || polling)return
  const receipts=document.querySelectorAll('[data-request-id][data-state="checking"],.result[data-state="transferring"]')
  if(!receipts.length)return
  polling=true
  try{
    const snapshot=await api('requests')
    const transfers=snapshot.some(r=>r.state==='transferring')?await api('queue').catch(()=>null):null
    for(const node of receipts){
      if(!node.isConnected)continue
      const r=snapshot.find(r=>r.id===node.dataset.requestId)
      if(!r)continue
      if(r.state==='ready'&&node.closest('#ranking')&&watch?.session&&!watch.session.current){
        const session=watch.session
        const catalog=await api('home')
        if(isActive(session)&&!session.current){
          if(!catalog.library.some(e=>normalized(e.title)===normalized(r.title)&&
             (!r.episode||e.episode===episodeCode(r.season,r.episode))))continue
          items=catalog.library
          state=catalog
          displaySeason(watch.season,watch.ep)
          continue
        }
      }
      const job=transfers?.rows.find(j=>j.request===r.id)
      if(job&&r.state==="transferring")r.message=job.progress===1?'Downloaded · verifying video and audio…':
        Math.floor(job.progress*100)+'% · '+bytes(job.speed)+'/s · '+(job.state==='stalledDL'?'Waiting for peers':job.state)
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
  return `<section class="discover"><div class="heading"><h1>Discover</h1><a class="accent" href="#books">Audiobooks →</a></div>${categoryTabs()}</section>${rankings()}<section><h2>From your feeds</h2>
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
  if(source)modal.querySelector('select[name=kind]').value=source.kind
}
const settingsTabs={settings:'Overview',connections:'Connections',queue:'Queue',sources:'Sources',streaming:'Online video'}
function settingsNav(){
  return `<section class="settings-nav"><small>Settings</small><div class="actions">
    ${Object.entries(settingsTabs).map(([key,name])=>`<a class="button" href="#${key}" ${page()===key?'aria-current="page"':''}>${settingsIcon(key)}${name}</a>`).join('')}
  </div></section>`
}
function settings(){
  const cards=[
    ['connections','Connections','Check the server, test qBittorrent or pair a TV','Device setup'],
    ['queue','Queue','Requests, progress and transfers',state.requests.length+' requests'],
    ['sources','Sources','Feeds and connection health',state.sources.filter(s=>s.enabled).length+' active'],
    ['streaming','Online video','Stream languages, links and source checks',(state.streams?.sources?.length||0)+' feeds']
  ]
  return `<section class="settings-cards">${cards.map(([key,title,body,info])=>`<a href="#${key}">${settingsIcon(key)}<small>${esc(info)}</small><h2>${title}</h2><p>${body}</p></a>`).join('')}${preferences()}</section>`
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
  document.querySelectorAll('header nav a').forEach(a=>{
    const selected=a.hash==='#'+(Object.hasOwn(settingsTabs,page())?'settings':page())
    a.classList.toggle('active',selected)
    if(selected)a.setAttribute('aria-current','page')
    else a.removeAttribute('aria-current')
  })
  $('#books audio')?.dispose?.();$('#books audio')?.pause()
  leaveWatch()
  const opening=()=>'<section id="opening" role="status">Finding title…</section>'
  const screens={books,library,connections,streaming,discover,queue,sources,search,settings,watch:opening,title:opening}
  main.innerHTML=(Object.hasOwn(settingsTabs,page())?settingsNav():'')+(Object.hasOwn(screens,page())?screens[page()]():home())
  document.body.dataset.page=page()
  const currentTab=$('.settings-nav [aria-current]')
  if(currentTab)currentTab.parentElement.scrollLeft=currentTab.offsetLeft-currentTab.parentElement.offsetLeft-12
  if(page()==='books')initBooks().catch(fail)
  if(page()==='connections')Promise.resolve(initConnections()).catch(fail)
  if(['watch','title'].includes(page()))startWatch(current).catch(fail)
  if(['home','discover'].includes(page()))startRankings()
  if(page()==='streaming')initStreaming().catch(fail)
  if($('#client')) client()
  if($('#find'))startSearch()
  if(!state.scanned&&page()==='home') setTimeout(()=>{if(current===view)refresh().catch(fail)},2000)
}
function fail(e){
  if(!state && $('.opening')){
    $('.opening').innerHTML='<img src="/cue.svg" alt="" width="64" height="64"><h2>Can’t reach your library</h2><p>Check the server or your local connection.</p>'+button('Reconnect','refresh','','primary')
    return
  }
  notify(e.message||'Please try again')
}
// A second tap on the current tab returns to its top without resetting filters.
$('header nav').addEventListener('click',event=>{
  const current=event.target.closest('a[aria-current=page]')
  if(!current||current.hash!=='#'+page()||event.metaKey||event.ctrlKey||event.shiftKey||event.altKey)return
  event.preventDefault()
  scrollTo(0,0)
  if(page()==='search')$('#find input').focus({preventScroll:true})
})
window.onhashchange=()=>{leaveWatch();theater.close();modal.close();scrollTo(0,0);refresh().catch(fail)}
window.addEventListener('keydown',event=>{
  if(event.key!=='/'||event.altKey||event.ctrlKey||event.metaKey||modal.open||theater.open||event.target.matches('input,select,textarea'))return
  event.preventDefault()
  if($('#find'))$('#find input').focus()
  else location.hash='search'
})
setInterval(()=>{if(!document.hidden&&!modal.open&&!theater.open&&page()==='queue'&&!main.querySelector('button:disabled'))refresh().catch(fail)},15000)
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
      if(matchMedia('(pointer:coarse)').matches)form.querySelector('input').blur()
      if(query.length<2)throw Error('Enter at least two characters.')
      if(searchKind()!=='all')return searchNow()
      submit.textContent='Searching…'
      box.innerHTML=section('Searching your sources…','')
      const rows=await api('search',{query})
      if(form.querySelector('input').value.trim()===query){
        const none=empty('No releases matched. Request the title to keep looking as new items arrive.')
        box.innerHTML=section('From your feeds',rows.length?`<details class="raw-releases"><summary>${rows.length} releases · Compare sources</summary>${releases(rows)}</details>`:none+button('Request by title','by-title'))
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
modal.onclose=()=>{if(!modal.open)modal.innerHTML=''}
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
        openPlayer(e,action==='restart'?0:resume(e))
        break
      }
      case 'save': {
        const saved=!state.saved[id]
        await api('save',{id,saved})
        state.saved[id]=saved?Date.now()/1000:null
        b.textContent=saved?'✓ In my list':'+ My list'
        if(page()==='home'){main.innerHTML=home();startRankings()}
        if(page()==='library')main.innerHTML=library()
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
      case 'watch-local': modal.close();location.hash='title?library='+encodeURIComponent(id);break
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
window.addEventListener('DOMContentLoaded',()=>refresh().catch(fail),{once:true})
