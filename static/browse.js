'use strict'
// Search the local snapshot immediately. Online catalogs arrive independently.
const normalized=s=>String(s||'').toLowerCase().replace(/[^\p{L}\p{N}]+/gu,' ').trim()
const seasonPattern=/\s+(?:season\s+(\d+)|(\d+)(?:st|nd|rd|th) season|s(\d+))$/i
const seriesName=t=>t.replace(seasonPattern,'').trim()
const seasonOf=t=>Number((t.match(seasonPattern)||[]).slice(1).find(Boolean)||1)
const episodeCode=(s,e)=>'S'+String(s).padStart(2,'0')+'E'+String(e).padStart(2,'0')
const serial=r=>!['MOVIE','SPECIAL','MUSIC'].includes(r.format)
const studio=new Map()
let lookupTimer,lookupId=0
function optionsFor(r){
  const season=seasonOf(r.title), title=seriesName(r.title)
  const local=items.filter(e=>normalized(e.title)===normalized(title)&&
    (serial(r)?e.kind==='Series'&&Number(/^S(\d+)E/i.exec(e.episode)?.[1])===season:
    e.kind==='Movie'&&(!r.year||!e.year||Number(e.year)===Number(r.year))))
  return {title,season,local}
}
function showInfo(r){
  const format=({MOVIE:'Movie',SERIES:'Series',TV:'TV series',TV_SHORT:'Short series',SPECIAL:'Special'})[r.format]||r.format
  return [r.year,format,r.aired!=null&&serial(r)?r.aired+(r.episodes>r.aired?' of '+r.episodes:'')+(r.status==='RELEASING'?' aired':' episodes'):null].filter(Boolean).join(' · ')
}
function artwork(r){
  const valid=/^\/(?:anime-cover|screen-cover)\/[a-z0-9_.-]+$/i.test(r.poster||'')
  return valid?`<img loading="lazy" src="${esc(r.poster)}" alt="">`:''
}
function coverCard(r){
  const {local}=optionsFor(r)
  const flag=local.length?(serial(r)?local.length+' in library':'Play now'):r.status==='RELEASING'?'On air':''
  return `<button class="card match-card" data-show="${esc(r.id)}">
    <span class="poster"><b>${esc(r.title)}</b>${artwork(r)}${flag?`<i>${esc(flag)}</i>`:''}</span>
    <strong>${esc(r.title)}</strong><span class="soft">${esc(showInfo(r))}</span>
  </button>`
}
function search(){
  return `<section class="find-page">
    <h1>Search</h1>
    <form id="find" role="search">
      <svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><circle cx="10" cy="10" r="7"/><path d="M15 15l7 7"/></svg>
      <input type="search" aria-label="Title" placeholder="Movies, anime, series" minlength="2" required maxlength="160" autocomplete="off">
      <button class="primary">Search</button>
    </form>
    <div class="find-meta"><span id="feedback" role="status">Search your library and online catalogs</span>
      ${button('Request by title','by-title','','plain')}</div>
  </section>
  <div id="matches"></div><div id="local"></div><div id="remote" aria-live="polite"></div>`
}
function local(){
  const input=$('#find input'),term=input.value.trim(), query=normalized(term)
  const id=++lookupId
  clearTimeout(lookupTimer)
  studio.clear()
  $('#matches').replaceChildren()
  const match=text=>normalized(text).includes(query)
  const rows=items.filter(e=>match(e.title+' '+e.episode))
  $('#local').innerHTML=(rows.length?section(query?'In your library':'Recently added',grid(unique(rows).slice(0,18))):'')+streamingMatches(term)
  $('#remote').replaceChildren()
  $('#feedback').textContent=query.length>=2?'Finding titles…':'Search your library and online catalogs'
  if(query.length<2)return
  lookupTimer=setTimeout(()=>catalogs(term,id),430)
}
async function catalogs(query,id){
  const current=()=>id===lookupId&&$('#find input')?.value.trim()===query
  const results={}, errors=[]
  const draw=()=>{
    if(!current())return
    const seen=new Set(), rows=[]
    for(const r of [...(results.stream_anime||[]),...(results.screen||[])]){
      const key=normalized(r.title)+'-'+r.year+'-'+serial(r)
      if(seen.has(key))continue
      seen.add(key)
      studio.set(String(r.id),r)
      rows.push(r)
    }
    const exact=normalized(query)
    const priority=r=>(normalized(r.title).startsWith(exact)?10:0)+(r.status==='RELEASING'?5:0)+(normalized(r.title)===exact?3:0)+(r.format==='TV'?1:0)
    rows.sort((a,b)=>priority(b)-priority(a))
    const done=Object.keys(results).length===2
    const counts=rows.length+' title'+(rows.length===1?'':'s')
    $('#feedback').textContent=rows.length?counts+(done?'':' · still looking…'):
      done?(errors.length?'Online catalog unavailable. Search your feeds or try again.':'No catalog match. Search your feeds or request a title.'):'Finding titles…'
    $('#matches').innerHTML=rows.length?section('Top matches','<div class="grid matches">'+rows.map(coverCard).join('')+'</div>'):''
    if(done&&rows.length&&errors.length)$('#feedback').textContent+=' · one catalog unavailable'
    if(rows.length&&pendingSelection&&pendingSelection.query===query){
      const row=studio.get(pendingSelection.id)
      if(row){const {episode}=pendingSelection;pendingSelection=null;showTitle(row,episode)}
    }
  }
  for(const route of ['stream_anime','screen']){
    const load=async retry=>{
      if(!current())return
      try{results[route]=await api(route,{query})}
      catch(e){
        if(retry&&e.message.includes('two seconds'))return setTimeout(()=>load(false),2050)
        results[route]=[];errors.push(route)
      }
      draw()
    }
    load(true)
  }
}
let pendingSelection
function startSearch(){
  const input=$('#find input')
  input.oninput=()=>{pendingSelection=null;local()}
  const params=new URLSearchParams(location.hash.split('?')[1])
  input.value=(params.get('q')||'').slice(0,160)
  pendingSelection=params.has('show')?{query:input.value,id:params.get('show'),episode:Number(params.get('ep'))}:null
  if(!input.value)input.focus({preventScroll:true})
  local()
}

async function sendBest(b,route,spec){
  b.disabled=true
  try{
    const result=await api(route,spec)
    storeRequest(result)
    if(b.isConnected){$('#ranking').innerHTML=requestResult(result);b.remove()}
    else notify(result.message)
  }catch(e){b.disabled=false;fail(e)}
}
document.addEventListener('click',e=>{
  const b=e.target.closest('[data-show]')
  if(b)showTitle(studio.get(b.dataset.show))
})
