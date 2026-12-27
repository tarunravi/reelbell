'use strict'
// Search the local snapshot immediately. Online catalogs arrive independently.
const normalized=s=>String(s||'').toLowerCase().replace(/[^\p{L}\p{N}]+/gu,' ').trim()
const seasonPattern=/\s+(?:season\s+(\d+)|(\d+)(?:st|nd|rd|th) season|s(\d+))$/i
const seriesName=t=>t.replace(seasonPattern,'').trim()
const seasonOf=t=>Number((t.match(seasonPattern)||[]).slice(1).find(Boolean)||1)
const episodeCode=(s,e)=>'S'+String(s).padStart(2,'0')+'E'+String(e).padStart(2,'0')
const serial=r=>!['MOVIE','SPECIAL','MUSIC'].includes(r.format)
const studio=new Map()
let lookupTimer,lookup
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
  const flag=local.length?(serial(r)?local.length+' in library':'Play now'):r.status==='RELEASING'?'On air':r.feedCount?r.feedCount+(r.feedCount===1?' feed':' feeds'):''
  return `<button class="card match-card${artwork(r)?'':' no-art'}" data-show="${esc(r.id)}">
    <span class="poster"><b>${esc(r.title)}</b>${artwork(r)}${flag?`<i>${esc(flag)}</i>`:''}</span>
    <strong>${esc(r.title)}</strong><span class="soft">${esc(showInfo(r))}</span>
  </button>`
}

const searchKinds={all:'All',anime:'Anime',series:'TV shows',movie:'Movies'}
const searchKind=()=>$('#search-types [aria-pressed=true]')?.dataset.searchType||'all'
function searchHash(query,type=searchKind()){
  const params=new URLSearchParams()
  if(query)params.set('q',query)
  if(type!=='all'&&Object.hasOwn(searchKinds,type))params.set('type',type)
  return params.size?'#search?'+params:'#search'
}
function search(){
  return `<section class="find-page">
    <h1>Search</h1>
    <form id="find" role="search">
      <svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><circle cx="10" cy="10" r="7"/><path d="M15 15l7 7"/></svg>
      <input type="search" enterkeyhint="search" autocapitalize="off" spellcheck="false" aria-label="Title" placeholder="Movies, anime, TV shows" minlength="2" required maxlength="160" autocomplete="off">
      <button class="primary">Search</button>
    </form>
    <div class="actions categories" id="search-types" role="group" aria-label="Search type">
      ${Object.entries(searchKinds).map(([type,name])=>`<button type="button" data-search-type="${type}" aria-pressed="${type==='all'}">${name}</button>`).join('')}
    </div>
    <div class="find-meta"><span id="feedback" role="status">Search your library and online catalogs</span>
      ${button('Request by title','by-title','','plain')}</div>
  </section>
  <div id="matches"></div><div id="local"></div><div id="remote" aria-live="polite"></div>`
}
function setSearchType(type){
  if(!Object.hasOwn(searchKinds,type))type='all'
  for(const b of $('#search-types').children)b.setAttribute('aria-pressed',b.dataset.searchType===type)
  $('#find input').placeholder=type==='all'?'Movies, anime, TV shows':searchKinds[type]
  // Raw releases and standalone streams have no reliable media type.
  $('#remote').hidden=type!=='all'
}
function searchLibrary(term,type,anime){
  const query=normalized(term)
  const rows=items.filter(e=>{
    if(!normalized(e.title+' '+e.episode).includes(query))return false
    if(type==='all')return true
    if(type==='movie')return e.kind==='Movie'
    if(type==='series')return e.kind==='Series'
    if(e.animeId||e.genres?.some(g=>normalized(g)==='anime'))return true
    // Animation alone isn't proof of anime. Prefer a matching catalog entry.
    return anime.some(r=>serial(r)===(e.kind==='Series')&&normalized(seriesName(r.title))===normalized(e.title)&&
      (!r.year||!e.year||Number(r.year)===Number(e.year)))
  })
  $('#local').innerHTML=(rows.length?section(query?'In your library':'Recently added',grid(unique(rows).slice(0,18))):'')+
    (type==='all'?streamingMatches(term):'')
}
const searchRoutes=()=>searchKind()==='anime'?['stream_anime']:['stream_anime','screen']
function drawSearch(session){
  const {input,term,results,errors}=session
  if(session!==lookup||!input.isConnected)return
  const type=searchKind(),query=normalized(term)
  const anime=results.stream_anime||[],screen=results.screen||[]
  searchLibrary(term,type,anime)
  if(query.length<2){
    $('#feedback').textContent=query?'Enter at least two characters.':'Search your library and online catalogs'
    return
  }
  // Anime is a catalog category. Movies and TV shows also include matching
  // anime formats. Keep one card per title, year and format across catalogs.
  const candidates=type==='anime'?anime:type==='movie'?[...screen,...anime]:[...anime,...screen]
  const seen=new Set(),rows=[]
  for(const r of candidates){
    if(type==='movie'&&r.format!=='MOVIE')continue
    if(type==='series'&&!['SERIES','TV','TV_SHORT'].includes(r.format))continue
    studio.set(String(r.id),r)
    const key=normalized(r.title)+'-'+r.year+'-'+serial(r)
    if(seen.has(key))continue
    seen.add(key)
    rows.push(r)
  }
  const priority=r=>(normalized(r.title).startsWith(query)?10:0)+(r.status==='RELEASING'?5:0)+(normalized(r.title)===query?3:0)+(r.format==='TV'?1:0)
  rows.sort((a,b)=>priority(b)-priority(a))
  const routes=searchRoutes(),done=routes.every(route=>results[route]),failed=routes.some(route=>errors.has(route))
  const counts=rows.length+' title'+(rows.length===1?'':'s')
  $('#feedback').textContent=rows.length?counts+(!done?' · still looking…':failed?' · one catalog unavailable':''):
    !done?'Finding titles…':failed?'Online catalog unavailable. Try again.':
    type==='all'?'No catalog match. Search your feeds or request a title.':'No catalog matches in '+searchKinds[type]+'. Try All.'
  $('#matches').innerHTML=rows.length?section('Top matches','<div class="grid matches">'+rows.map(coverCard).join('')+'</div>'):''
  if(pendingSelection&&pendingSelection.query===term){
    const row=studio.get(pendingSelection.id)
    if(row){const {episode}=pendingSelection;pendingSelection=null;showTitle(row,episode)}
  }
}
function searchNow(){
  const session=lookup
  clearTimeout(lookupTimer)
  if(!session||normalized(session.term).length<2)return
  const current=()=>session===lookup&&session.input.isConnected
  for(const route of searchRoutes()){
    if(session.requested.has(route))continue
    session.requested.add(route)
    session.errors.delete(route)
    delete session.results[route]
    const load=async retry=>{
      if(!current())return
      try{session.results[route]=await api(route,{query:session.term})}
      catch(e){
        if(retry&&e.message.includes('two seconds'))return setTimeout(()=>load(false),2050)
        session.results[route]=[]
        session.errors.add(route)
        session.requested.delete(route)
      }
      drawSearch(session)
    }
    load(true)
  }
}
function local(){
  const input=$('#find input'),term=input.value.trim()
  clearTimeout(lookupTimer)
  studio.clear()
  $('#matches').replaceChildren()
  $('#remote').replaceChildren()
  lookup={input,term,results:{},errors:new Set(),requested:new Set()}
  drawSearch(lookup)
  if(normalized(term).length>=2)lookupTimer=setTimeout(searchNow,430)
}
let pendingSelection
function startSearch(){
  const input=$('#find input')
  const params=new URLSearchParams(location.hash.split('?')[1])
  input.value=(params.get('q')||'').slice(0,160)
  setSearchType(params.get('type'))
  pendingSelection=params.has('show')?{query:input.value,id:params.get('show'),episode:Number(params.get('ep'))}:null
  const remember=()=>{
    pendingSelection=null
    history.replaceState(null,'',searchHash(input.value.trim()))
  }
  input.oninput=()=>{remember();local()}
  $('#search-types').onclick=e=>{
    const type=e.target.closest('button')?.dataset.searchType
    if(!type||type===searchKind())return
    setSearchType(type)
    remember()
    drawSearch(lookup)
    searchNow()
  }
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
