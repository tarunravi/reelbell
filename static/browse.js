'use strict'
// Search the local snapshot immediately. Online catalogs arrive independently.
const normalized=s=>String(s||'').toLowerCase().replace(/[^\p{L}\p{N}]+/gu,' ').trim()
const seasonPattern=/\s+(?:season\s+(\d+)|(\d+)(?:st|nd|rd|th) season|s(\d+))$/i
const seriesName=t=>t.replace(seasonPattern,'').trim()
const seasonOf=t=>Number((t.match(seasonPattern)||[]).slice(1).find(Boolean)||1)
const episodeCode=(s,e)=>'S'+String(s).padStart(2,'0')+'E'+String(e).padStart(2,'0')
const serial=r=>!['MOVIE','SPECIAL','MUSIC'].includes(r.format)
const studio=new Map()
let lookupTimer,lookupId=0,selectedShow=null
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

function showTitle(r,preferred,seasonNumber){
  const options=optionsFor(r)
  const title=options.title
  const active=r.seasons?.find(s=>s.season===seasonNumber)||r.seasons?.at(-1)
  const season=active?.season??options.season
  const local=active?items.filter(e=>e.kind==='Series'&&normalized(e.title)===normalized(title)&&Number(/^S(\d+)E/i.exec(e.episode)?.[1])===season):options.local
  const numbers=local.map(e=>Number(/E(\d+)$/i.exec(e.episode)?.[1])||0)
  const known=active||r.aired!=null||r.status==='FINISHED'&&r.episodes!=null
  const count=active?.episodes.length??(known?r.aired??r.episodes:Math.max(1,...numbers))
  const episodes=active?.episodes||Array.from({length:Math.min(count,9999)},(_,i)=>i+1)
  const ep=episodes.includes(preferred)?preferred:episodes.at(-1)||0
  selectedShow={r,title,season,local,ep,episodes}
  const controls=serial(r)?`<div class="episode-heading">
    <h2>Episodes</h2>
    ${active?`<select aria-label="Season" id="season-menu">${r.seasons.map(s=>`<option value="${s.season}" ${s===active?'selected':''}>Season ${s.season}</option>`).join('')}</select>`:known?`<span>Season ${season}</span>`:''}
    ${count>40?`<select aria-label="Episode range" id="ranges">${Array.from({length:Math.ceil(count/40)},(_,i)=>`<option value="${i}">${episodes[i*40]} – ${episodes[Math.min(count,(i+1)*40)-1]}</option>`).join('')}</select>`:''}
    ${!known?`<label>Season <input id="choose-season" type="number" min="1" max="999" value="${season}"></label>
      <label>Episode <input id="choose-ep" type="number" min="1" max="9999" value="${ep}"></label><button data-go-ep>Go</button>`:''}
    </div><div id="episodes" role="group" aria-label="Episodes"></div>`:''
  show(`<article class="title-view">
    <div class="title-back">${artwork(r)}</div>
    <div class="title-main"><div class="cover">${artwork(r)}</div><div>
      <small>${esc(showInfo(r))}</small><h1>${esc(r.title)}</h1>
      <div class="traits">${r.score?`<strong>★ ${(r.score/10).toFixed(1)}</strong>`:''}${(r.genres||[]).slice(0,4).map(g=>`<span>${esc(g)}</span>`).join('')}</div>
      <p>${esc(r.synopsis)}</p>
      ${r.nextAt&&r.nextEpisode?`<div class="premiere">Episode ${r.nextEpisode} · ${esc(date(r.nextAt))}</div>`:''}
    </div></div>
    <div class="watch-panel">${controls}<div id="watch-choice"></div></div>
  </article>`)
  if($('#ranges')){
    $('#ranges').value=String(Math.floor(episodes.indexOf(ep)/40))
    $('#ranges').onchange=()=>chooseEpisode(episodes[Number($('#ranges').value)*40])
  }
  if($('#season-menu'))$('#season-menu').onchange=()=>showTitle(r,null,Number($('#season-menu').value))
  if(r.format==='SERIES'&&!r.seasons){
    const panel=$('#watch-choice')
    panel.innerHTML='<p>Finding episodes…</p>'
    api('seasons',{id:r.id}).catch(()=>[]).then(rows=>{
      if(!panel.isConnected||panel.dataset.chosen)return
      r.seasons=rows
      if(rows.length)showTitle(r,preferred,seasonNumber)
      else chooseEpisode(ep)
    })
  }else chooseEpisode(ep)
}
function chooseEpisode(ep){
  const s=selectedShow,{r,title,season,episodes}=s
  s.ep=ep
  const episode=serial(r)?episodeCode(season,ep):''
  const choices=items.filter(e=>normalized(e.title)===normalized(title)&&
    (serial(r)?e.kind==='Series'&&new RegExp('^S0*'+season+'E0*'+ep+'$','i').test(e.episode):s.local.includes(e)))
  const key=normalized(title+' '+episode)
  const streams=(state.streams?.items||[]).filter(e=>normalized(e.title)===key)
  if($('#episodes')){
    const start=Number($('#ranges')?.value||0)*40
    $('#episodes').innerHTML=episodes.slice(start,start+40).map(n=>{
      const local=s.local.find(e=>Number(/E(\d+)$/i.exec(e.episode)?.[1])===n&&Number(/^S(\d+)/i.exec(e.episode)?.[1])===season)
      return `<button data-ep="${n}" aria-label="Episode ${n}${local?', in library':''}" aria-pressed="${n===ep}">${n}${local?'<i></i>':''}</button>`
    }).join('')
  }
  const panel=$('#watch-choice')
  panel.dataset.chosen='true'
  if(!ep&&serial(r)){panel.innerHTML=empty('No episodes have aired yet.');return}
  const spec=serial(r)?{title,season,episode:ep}:{title:r.title,year:r.year}
  s.spec=spec
  panel.innerHTML=`<div class="now-choice">
    <div><small>${serial(r)?'Season '+season:'Movie'}</small><h2>${serial(r)?'Episode '+ep:esc(title)}</h2></div>
    <div class="watch-actions">
      ${choices.map(playButton).join('')}
      ${streams.map(v=>`<button class="primary" data-stream="play" data-id="${esc(v.id)}">Play · ${esc(v.source)}</button>`).join('')}
      <span id="online"></span>
      ${choices.length?'':`<button id="best" disabled>Checking downloads…</button>`}
    </div></div>
    <div id="audio-options"></div><div id="online-status" role="status"></div>
    <div id="ranking"></div>`
  const online=$('#online'),ranking=$('#ranking'),best=$('#best')
  if(choices.length)loadTracks(choices[0],$('#audio-options'))
  if(serial(r)&&typeof r.id==='number'){
    const onlineTitle=season===seasonOf(r.title)?r.title:title+' Season '+season
    online.textContent='Checking stream…'
    api('episode_page',{title:onlineTitle,episode:ep}).then(provider=>{
      if(!online.isConnected)return
      if(!provider.url){online.textContent=choices.length?'':'No verified stream';return}
      online.innerHTML=`<button class="${choices.length?'':'primary'}">Watch on ${esc(provider.name)} ↗</button>`
      online.querySelector('button').onclick=ev=>launchProvider(ev.currentTarget,provider)
      $('#online-status').textContent='Opens a private window through the home VPN. Choose a server and language there.'
    }).catch(()=>{online.textContent='Stream check unavailable'})
  }
  if(choices.length)return
  const setRequest=()=>{
    best.textContent='Request when available'
    best.disabled=false
    best.onclick=()=>sendBest(best,'request',{...spec,kind:serial(r)?'episode':'movie'})
  }
  api('picks',spec).then(rows=>{
    if(!ranking.isConnected)return
    if(!rows.length){
      ranking.innerHTML='<p>No exact download available from your feeds.</p>'
      setRequest()
      return
    }
    const first=rows[0]
    best.disabled=false
    best.textContent='↓ Download'
    best.onclick=()=>sendBest(best,'download',spec)
    ranking.innerHTML=`<details class="pick-list"><summary>Listed by ${esc(first.source)} · ${esc(first.reason)} · ${rows.length} match${rows.length===1?'':'es'}</summary>
      ${rows.map(releaseRow).join('')}</details>`
  }).catch(e=>{
    if(ranking.isConnected){ranking.innerHTML=`<p>${esc(e.message)}</p>`;setRequest()}
  })
}
async function loadTracks(entry,box){
  try{
    const data=await api('probe/'+entry.id)
    if(!box.isConnected)return
    const select=(rows,name,off,initial)=>rows?.length?`<label>${name}<select aria-label="${name}">${off?'<option value="-1">Off</option>':''}${rows.map(t=>`<option value="${t.index}" ${initial===t.index?'selected':''}>${esc(t.label)}</option>`).join('')}</select></label>`:''
    box.innerHTML=(data.width&&data.height?`<span class="soft">${data.width} × ${data.height}</span>`:'')+select(data.audio,'Audio',false,data.defaultAudio)+select(data.subtitles,'Subtitles',true,-1)
    const play=box.parentNode.querySelector('[data-action=play]')
    if(play)play.onclick=e=>{
      e.stopPropagation()
      const audio=box.querySelector('[aria-label=Audio]'),sub=box.querySelector('[aria-label=Subtitles]')
      openPlayer(entry,resume(entry),{audio:audio?Number(audio.value):undefined,subtitle:sub?Number(sub.value):undefined})
    }
  }catch{}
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
async function launchProvider(b,provider){
  const status=$('#online-status')
  b.disabled=true
  status.textContent='Connecting to the private player…'
  try{
    const res=await fetch('http://127.0.0.1:19249/watch',{method:'POST',credentials:'omit',redirect:'error',headers:{'Content-Type':'application/json'},body:JSON.stringify({url:provider.url}),signal:AbortSignal.timeout(16000)})
    const data=await res.json()
    status.textContent=data.ok?'Player window opened. Press Play there.':data.error
  }catch{status.textContent='Could not reach the Mac player. Check the Cuehouse helper and VPN.'}
  finally{b.disabled=false}
}
document.addEventListener('click',e=>{
  const b=e.target.closest('[data-show],[data-ep],[data-go-ep]')
  if(!b)return
  if(b.dataset.show)return showTitle(studio.get(b.dataset.show))
  if(b.dataset.ep)return chooseEpisode(Number(b.dataset.ep))
  if(!$('#choose-ep').reportValidity()||!$('#choose-season').reportValidity())return
  const ep=Number($('#choose-ep').value)
  const season=Number($('#choose-season').value)
  if(!ep||!season)return
  selectedShow.season=season
  selectedShow.episodes=[]
  chooseEpisode(ep)
})
