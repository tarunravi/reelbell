'use strict'
const charts={anime:'Top anime',series:'Top shows',movie:'Top movies'}
const rankings=()=>Object.keys(charts).filter(k=>page()!=='home'||chartEnabled(k)).map(key=>`<div id="chart-${key}" class="chart"></div>`).join('')
function homeCharts(){
  if(!Object.keys(charts).some(chartEnabled))return '<section><a href="#settings">Show charts in Settings →</a></section>'
  return `<section class="chart-header"><div class="heading"><h2>Top 10</h2>
    <div class="chart-period" role="group" aria-label="Chart period">
      <button data-days="7" aria-pressed="true">This week</button>
      <button data-days="30" aria-pressed="false">This month</button>
    </div></div><p class="soft">Daily AniList and Cinemeta rankings, boosted by matches in your feeds · Last 7 days.</p></section>
    <div id="home-charts">${rankings()}</div>`
}
function startRankings(days=7){
  const home=document.querySelector('#home-charts')
  if(home){
    const controls=document.querySelector('.chart-period')
    controls.onclick=e=>{
      const button=e.target.closest('[data-days]')
      if(!button||button.getAttribute('aria-pressed')==='true')return
      for(const item of controls.children)item.setAttribute('aria-pressed',String(item===button))
      const count=Number(button.dataset.days)
      document.querySelector('.chart-header p').textContent='Daily AniList and Cinemeta rankings, boosted by matches in your feeds · Last '+count+' days.'
      home.innerHTML=rankings()
      startRankings(count)
    }
  }
  studio.clear()
  for(const [kind,name] of Object.entries(charts)){
    const slot=$('#chart-'+kind)
    if(!slot)continue
    slot.innerHTML=section(name,'<div class="chart-wait" role="status" aria-label="Loading titles">'+ '<i></i>'.repeat(8)+'</div>')
    api('trending',home?{kind,days}:{kind}).then(rows=>{
      if(!slot.isConnected)return
      const hadTitles=rows.length>0
      rows=rows.map((r,i)=>({...r,chartRank:i+1})).filter(r=>artwork(r))
      slot.hidden=hadTitles&&!rows.length
      if(home)rows=rows.slice(0,10)
      for(const r of rows)studio.set(String(r.id),r)
      if(home)featureLane(home,kind,rows)
      slot.innerHTML=rows.length?shelf(name,rows.map(r=>`<div class="place"><span>${r.chartRank}</span>${coverCard(r)}</div>`).join('')):chartEmpty(kind)
    }).catch(()=>{if(slot.isConnected){slot.innerHTML=chartEmpty(kind);if(home)featureLane(home,kind,[])}})
  }
}

document.addEventListener('error',e=>{
  if(!(e.target instanceof HTMLImageElement))return
  const card=e.target.closest('.match-card')
  if(!card)return
  const place=card.closest('.place')
  if(!place){card.classList.add('no-art');return}
  const slot=place.closest('.chart')
  place.remove()
  if(slot&&!slot.querySelector('.place')){slot.hidden=true;slot.replaceChildren()}
},true)
let watch
const sliceSize=40
function leaveWatch(){
  if(!watch)return
  document.title='Cuehouse'
  watch.railObserver?.disconnect()
  watch=null
  teardownPlayer()
}
function showTitle(r,episode){
  if(!r)return
  const search=$('#find input')?.value.trim()
  if(search)history.replaceState(null,'',searchHash(search))
  const params=new URLSearchParams({q:r.title,show:r.id})
  if(search)params.set('from',search)
  if(search&&searchKind()!=='all')params.set('type',searchKind())
  if(episode)params.set('ep',episode)
  location.hash=(serial(r)&&!episode?'title?':'watch?')+params
}
function libraryShow(e){
  const groups=new Map()
  for(const row of items.filter(v=>v.kind==='Series'&&v.title===e.title)){
    const match=/^S(\d+)E(\d+)$/i.exec(row.episode)
    if(!match)continue
    const season=Number(match[1])
    if(!groups.has(season))groups.set(season,new Set())
    groups.get(season).add(Number(match[2]))
  }
  const seasons=Array.from(groups,([season,eps])=>({season,episodes:[...eps].sort((a,b)=>a-b)})).sort((a,b)=>a.season-b.season)
  return {title:e.title,format:'SERIES',year:e.year,genres:e.genres,synopsis:e.overview,localId:e.id,seasons}
}
async function startWatch(ticket){
  const p=new URLSearchParams(location.hash.split('?')[1])
  const id=p.get('show'),entry=item(p.get('library'))
  const active=()=>ticket===view&&['watch','title'].includes(page())
  let r=entry?libraryShow(entry):studio.get(id)
  try{
    if(!r&&id){
      const query=p.get('q')
      const route=/^\d+$/.test(id)?'stream_anime':'screen'
      const rows=await api(route,{query}).catch(async error=>{
        if(!error.message.includes('two seconds'))throw error
        await new Promise(done=>setTimeout(done,2100))
        return active()?api(route,{query}):[]
      })
      if(!active())return
      for(const row of rows)studio.set(String(row.id),row)
      r=studio.get(id)
    }
    if(!r)throw Error('This title is no longer available. Search for it again.')
    if(r.format==='SERIES'&&!r.seasons){
      const rows=await api('seasons',{id:r.id}).catch(()=>[])
      if(!active())return
      if(rows.length)r.seasons=rows
    }
    document.title=r.title+' · Cuehouse'
    const localEpisode=/^S(\d+)E(\d+)$/i.exec(entry?.episode)
    if(page()==='watch'&&serial(r)&&!history.state?.fromSeries){
      const playTitle=history.state?.playTitle
      history.replaceState(null,'','#title?'+p)
      history.pushState({fromSeries:true,playTitle},'','#watch?'+p)
    }
    watch={r,params:p,language:'',quality:0,captionMode:'auto',autoNext:false}
    displaySeason(Number(p.get('s')||localEpisode?.[1]||-1),Number(p.get('ep')||localEpisode?.[2]))
    if(page()==='watch')related(watch)
    if(typeof r.id==='number'&&serial(r)){
      const w=watch
      api('episode_guide',{id:r.id}).then(guide=>{
        if(w!==watch)return
        w.guide=guide
        if(page()==='title')return titleEpisodes(w)
        episodeList(w,Number($('#ranges')?.value||0))
        episodeHeading(w)
      }).catch(()=>{})
    }
  }catch(err){
    if(active()){
      leaveWatch()
      main.innerHTML=section('Unable to open title',`<p>${esc(err.message)}</p><a class="accent" href="#search">Back to search</a>`)
    }
  }
}
const watchArt=r=>r.localId?image(item(r.localId),true):artwork(r)
async function related(w){
  const {r}=w, base=normalized(seriesName(r.title))
  const draw=()=>{
    if(watch!==w)return 0
    const same=row=>normalized(row.title).includes(base)
    const score=row=>(same(row)?100:0)+(row.genres||[]).filter(g=>r.genres?.includes(g)).length
    const rows=[...studio.values()].filter(row=>row.id!==r.id&&score(row)>0)
      .sort((a,b)=>score(b)-score(a)).slice(0,9)
    const list=$('#related')
    list.hidden=!rows.length
    list.innerHTML=`<h2>${rows.some(same)?'Related':'More like this'}</h2><div>${rows.map(row=>`<button data-show="${esc(row.id)}">
      <span>${artwork(row)}</span><span><strong>${esc(row.title)}</strong><em>${esc(showInfo(row))}</em></span></button>`).join('')}</div>`
    return rows.filter(same).length
  }
  if(draw()>=2||r.localId)return
  const lookup=()=>api(typeof r.id==='number'?'stream_anime':'screen',{query:seriesName(r.title)})
  let rows
  try{rows=await lookup()}
  catch(e){
    if(!e.message.includes('two seconds'))return
    await new Promise(done=>setTimeout(done,2100))
    if(watch!==w)return
    rows=await lookup().catch(()=>[])
  }
  if(watch!==w)return
  for(const row of rows)if(!studio.has(String(row.id)))studio.set(String(row.id),row)
  draw()
}
function displaySeason(number,preferred){
  const w=watch,{r,params}=w, options=optionsFor(r),series=serial(r)
  const active=r.seasons?.find(s=>s.season===number)||(page()==='title'?r.seasons?.find(s=>s.season>0):null)||r.seasons?.at(-1)
  const season=active?.season??(number>=0&&(r.aired==null&&r.episodes==null)?number:options.season)
  const local=series?items.filter(e=>e.kind==='Series'&&normalized(e.title)===normalized(options.title)&&Number(/^S(\d+)E/i.exec(e.episode)?.[1])===season):options.local
  const known=!!active||r.aired!=null||r.status==='FINISHED'&&r.episodes!=null
  const localNumbers=local.map(e=>Number(/E(\d+)$/i.exec(e.episode)?.[1])||0)
  const count=known?r.aired??r.episodes:Math.max(1,...localNumbers,Math.min(preferred||0,9999))
  const episodes=series?(active?.episodes||Array.from({length:Math.min(count,9999)},(_,i)=>i+1)):[]
  const ep=episodes.includes(preferred)?preferred:(page()==='title'?episodes[0]:episodes.at(-1))||0
  Object.assign(w,{season,local,episodes,title:options.title})
  if(page()==='title'){
    w.ep=ep
    return renderTitle(w)
  }
  if(series&&typeof r.id==='string'){
    api('episode_guide',{id:r.id,season}).then(guide=>{
      if(watch!==w||w.season!==season)return
      w.guide=guide
      episodeList(w,Number($('#ranges')?.value||0))
      episodeHeading(w)
    }).catch(()=>{})
  }
  const back=series?'#title?'+params:params.get('from')?searchHash(params.get('from'),params.get('type')):r.localId?'#library':'#home'
  const sidebar=series?`<aside id="chapters">
    <div class="watch-heading"><h2>Episodes</h2><span>${episodes.length}</span></div>
    <div class="chapter-tools">
    ${active?`<select aria-label="Season" id="season-menu">${r.seasons.map(s=>`<option value="${s.season}" ${s===active?'selected':''}>Season ${s.season}</option>`).join('')}</select>`:known?`<b>Season ${season}</b>`:
    `<label>Season <input id="choose-season" type="number" min="0" max="999" value="${season}" required></label>`}
    <input aria-label="Go to episode" inputmode="numeric" enterkeyhint="go" type="number" min="1" max="9999" placeholder="Find #" id="ep-number">
    ${episodes.length>sliceSize?`<select aria-label="Episode range" id="ranges">${Array.from({length:Math.ceil(episodes.length/sliceSize)},(_,i)=>`<option value="${i}">${episodes[i*sliceSize]} – ${episodes[Math.min(episodes.length,(i+1)*sliceSize)-1]}</option>`).join('')}</select>`:''}
    <select ${typeof r.id==='number'?'':'hidden'} id="watch-preference" aria-label="Preferred version"><option value="">Auto</option><option>Sub</option><option>Dub</option></select>
    </div><div id="episodes" role="group" aria-label="Episodes"></div>
    </aside>`:''
  teardownPlayer()
  main.innerHTML=`<div class="watch" id="watch-page">
    <div class="watch-title"><a href="${esc(back)}" aria-label="Go back">←</a><h1>${esc(r.title)}</h1>
    <button id="overview">${series?'Series':'Movie'} info</button></div>
    <div class="collection-actions"></div>
    <div class="viewing">${sidebar}<article id="watch-center"></article><aside id="related" hidden></aside></div></div>`
  collectionActions(w,$('.collection-actions'))
  $('#overview').onclick=()=>openOverview(w)
  if(series)$('.watch-title a').onclick=e=>{e.preventDefault();openOverview(w)}
  if(active)$('#season-menu').onchange=e=>{displaySeason(Number(e.target.value));related(w)}
  if(series){
    $('#watch-preference').value=w.language
    $('#watch-preference').onchange=e=>{
      w.language=e.target.value
      const session=w.session
      if(!session)return
      const source=bestSource(session,w.language)
      if(session.current&&source&&choiceKey(source)!==session.current)playSource(session,source,playerPosition())
      else renderSources(session)
    }
    if($('#ranges'))$('#ranges').onchange=e=>episodeList(w,Number(e.target.value))
    $('#episodes').onclick=e=>{
      const row=e.target.closest('[data-ep]')
      if(row)chooseEpisode(Number(row.dataset.ep),true)
    }
    const jump=()=>{
      const input=$('#ep-number'), n=Number(input.value), s=$('#choose-season')
      if(!input.value||!input.reportValidity()||s&&!s.reportValidity())return
      if(s&&(Number(s.value)!==season||!episodes.includes(n))){displaySeason(Number(s.value),n);related(w)}
      else if(episodes.includes(n)){input.value='';chooseEpisode(n,true)}
      else notify('That episode is unavailable in this season.')
    }
    $('#ep-number').onchange=jump
    $('#ep-number').onkeydown=e=>{if(e.key==='Enter'){e.preventDefault();jump()}}
  }
  chooseEpisode(ep,!!history.state?.playTitle)
}
function episodeName(w,n){
  const row=w.guide?.[n]
  return row&&(row.season===w.season&&row.episode===n||w.season===1&&row.absolute===n)?row.title:''
}
function episodeHeading(w){
  const title=$('.watch-bar>strong'),name=episodeName(w,w.ep)
  if(title&&w.ep)title.textContent='Episode '+w.ep+(name?' · '+name:'')
}
function episodeList(w,group){
  if(!$('#episodes'))return
  if($('#ranges'))$('#ranges').value=String(group)
  $('#episodes').innerHTML=w.episodes.slice(group*sliceSize,(group+1)*sliceSize).map(n=>{
    const e=w.local.find(v=>Number(/E(\d+)$/i.exec(v.episode)?.[1])===n)
    const tag=e?(historyFor(e).done?'Watched':resume(e)?'Resume':e.downloaded?'Downloaded':'In library'):''
    const path=episodeName(w,n)&&w.guide[n].still
    const thumb=/^\/episode-art\/[a-f0-9]{32}$/.test(path)?`<img loading="lazy" alt="" src="${esc(path)}">`:''
    return `<button data-ep="${n}" aria-label="Episode ${n}${tag?', '+tag:''}" aria-pressed="${n===w.ep}">
      ${thumb}<span>${String(n).padStart(2,'0')}</span><em>${esc(episodeName(w,n)||'Episode '+n)}</em>${e?`<i title="${tag}" aria-label="${tag}"></i>`:''}${n===w.ep?'<b aria-hidden="true">▶</b>':''}</button>`
  }).join('')
  for(const img of document.querySelectorAll('#episodes img'))img.onerror=()=>img.remove()
  const box=$('#episodes'),selected=box.querySelector('[aria-pressed=true]')
  if(selected)box.scrollTop=selected.offsetTop-box.offsetTop-(box.clientHeight-selected.clientHeight)/2
}

function chooseEpisode(ep,autoplay){
  const w=watch,{r,season,episodes,title}=w,series=serial(r)
  const pos=episodes.indexOf(ep)
  teardownPlayer()
  w.ep=ep
  w.params.set('s',season)
  if(ep)w.params.set('ep',ep)
  history.replaceState({fromSeries:history.state?.fromSeries},'','#watch?'+w.params)
  episodeList(w,Math.max(0,Math.floor(pos/sliceSize)))
  const center=$('#watch-center')
  if(!ep&&series){center.innerHTML=empty('No episodes have aired yet.');return}
  const library=w.local.filter(e=>!series||Number(/E(\d+)$/i.exec(e.episode)?.[1])===ep)
  const spec=series?{title,season,episode:ep}:{title:r.title,year:r.year}
  if(series&&typeof r.id==='number')spec.animeId=r.id
  if(series&&r.year)spec.seriesYear=r.year
  const prev=episodes[pos-1],next=episodes[pos+1]
  const session=w.session={spec,library,local:[],online:[],failed:new Set(),next,pending:true,checking:true,autoplay}
  center.innerHTML=`<div id="watch-stage">
      <div class="still">${library.length?`<img src="/frame/${esc(library[0].id)}?at=12" alt="">`:watchArt(r)}</div>
      <div id="stage-prompt" role="status"><span>Checking sources…</span></div></div>
    <div class="watch-bar">
      <strong>${series?'Episode '+ep:esc(title)}</strong>
      ${series?'<button id="episode-jump" aria-controls="chapters">Episodes ↓</button>':''}
      ${series?`<div class="step">
        <button id="previous" ${prev?'':'disabled'}>‹ Prev</button><button id="advance" ${next?'':'disabled'}>Next ›</button>
        <label><input type="checkbox" id="auto-next" ${w.autoNext?'checked':''}>Auto next</label></div>`:''}
      <button id="expand-watch" aria-pressed="false">Expand</button>
    </div>
    <div class="watch-extras"><div id="download-choice"></div></div>
    <details class="servers"><summary>Sources <span id="source-count"></span></summary>
      <div class="watch-heading"><button id="recheck" disabled>Checking…</button></div>
      <div id="provider-checks"></div><div id="server-rows"></div><div class="server-status" role="status"></div>
    </details><div id="ranking"></div>
    ${r.nextAt&&r.nextEpisode?`<p class="schedule">Next release · Episode ${r.nextEpisode} · ${esc(date(r.nextAt))}</p>`:''}`
  episodeHeading(w)
  if(series){
    $('#episode-jump').onclick=()=>{
      $('#chapters').scrollIntoView({block:'start'})
      $('#episodes [aria-pressed=true]')?.focus({preventScroll:true})
    }
    $('#previous').onclick=()=>chooseEpisode(prev,true)
    $('#advance').onclick=()=>chooseEpisode(next,true)
    $('#auto-next').onchange=e=>w.autoNext=e.target.checked
  }
  const expand=$('#expand-watch'),pageBox=$('#watch-page')
  function syncExpand(){
    const wide=pageBox.classList.contains('expanded')
    expand.setAttribute('aria-pressed',String(wide))
    expand.textContent=wide?'Collapse':'Expand'
  }
  expand.onclick=()=>{pageBox.classList.toggle('expanded');syncExpand()}
  syncExpand()
  $('#recheck').onclick=()=>findOnline(session,true)
  if(library.length){
    $('#download-choice').innerHTML=`<a class="button save-copy" href="/download/${esc(library[0].id)}" download>↓ Save file</a><span>${library[0].downloaded?'Downloaded to server':'In library'} · ${bytes(library[0].size)}</span>`
  }else findDownloads(session)
  if(autoplay&&matchMedia('(max-width:800px), (max-height:500px) and (pointer:coarse)').matches)center.scrollIntoView({block:'start'})
  findLocal(session)
  findOnline(session,false)
}
const isActive=s=>watch?.session===s
async function findDownloads(s){
  const box=$('#download-choice'),rank=$('#ranking')
  const existing=state.requests.find(r=>r.title===s.spec.title&&r.episode===s.spec.episode&&
    r.season===s.spec.season&&Number(r.year||0)===Number(s.spec.year||0)&&
    (!s.spec.animeId||r.animeId===s.spec.animeId)&&r.state!=='cancelled'&&r.state!=='ready')
  if(existing){rank.innerHTML=requestResult(existing);return}
  box.innerHTML='<button id="best" disabled>Checking downloads…</button>'
  const best=$('#best')
  try{
    const rows=await api('picks',s.spec)
    if(!isActive(s))return
    if(rows.length){
      best.textContent='↓ Download to server'
      best.title='Send the highest-ranked match to qBittorrent'
      best.disabled=false
      best.onclick=()=>sendBest(best,'download',s.spec)
      box.insertAdjacentHTML('beforeend',`<span>${esc(rows[0].reason)} · ${esc(rows[0].source)}</span>`)
      rank.innerHTML=`<details class="pick-list"><summary>Compare ${rows.length} download${rows.length===1?'':'s'}</summary>${rows.map(releaseRow).join('')}</details>`
      return
    }
    rank.innerHTML='<p>No exact release for the server yet. Request it to keep checking your feeds.</p>'
  }catch(e){if(!isActive(s))return;rank.innerHTML=`<p>Downloads · ${esc(e.message)}</p>`}
  best.textContent='Request when available'
  best.disabled=false
  best.onclick=()=>sendBest(best,'request',{...s.spec,kind:s.spec.episode?'episode':'movie'})
}
async function findLocal(s){
  const anime=typeof watch.r.id==='number'
  const copies=await Promise.all(s.library.map(async entry=>{
    const info=await api('probe/'+entry.id).catch(()=>null)
    const base={entry,source:entry.downloaded?'Downloaded · Server':'Library',quality:info?.height?info.height+'p':'',ok:!!info}
    if(!info)return [{...base,error:'Could not open file'}]
    const jp=info.audio?.find(a=>['ja','jpn'].includes(a.language))
    const en=info.audio?.find(a=>['en','eng'].includes(a.language))
    const sub=info.subtitles?.find(t=>['en','eng'].includes(t.language)&&!/forced|signs/i.test(t.label))
    const rows=[]
    if(jp&&sub)rows.push({...base,language:'Sub',audio:jp.index,subtitle:sub.index})
    if(en&&(jp||anime))rows.push({...base,language:'Dub',audio:en.index})
    return rows.length?rows:[base]
  }))
  if(!isActive(s))return
  s.local=copies.flat()
  s.pending=false
  renderSources(s)
}
async function findOnline(s,refresh){
  s.checking=true
  if(refresh){s.rechecking=false;clearTimeout(s.retryTimer);s.failed.clear();s.message='';renderSources(s)}
  const {r}=watch
  try{
    const {animeId,seriesYear,...selection}=s.spec
    const payload={...selection,aliases:r.aliases||[],refresh}
    if(r.id)payload.id=r.id
    const data=state.splitChecks&&r.id?await checkProviders(s,payload):await api('stream_choices',payload)
    if(data.rows!==s.online)s.online=data.rows.map(entry=>({...entry,entry}))
    s.message=data.message
    if(s.online.length&&!s.online.some(row=>row.ok)){
      const reasons=[...new Set(s.online.filter(row=>row.error).map(row=>row.source+' · '+row.error))]
      if(reasons.length)s.message=reasons.join(' • ')
    }
  }catch(e){s.message=e.message;s.online=[]}
  if(!isActive(s))return
  s.checking=false
  s.refreshQuality?.()
  // An empty response can be a cold or slow index. Leave manual controls
  // available and retry once after the reader's five-second cooldown.
  clearTimeout(s.retryTimer)
  s.rechecking=!refresh&&r.id&&!s.online.length&&!s.library.length&&state.streams?.sources?.some(row=>row.kind==='index')
  if(s.rechecking)s.retryTimer=setTimeout(()=>{
    if(isActive(s)&&!s.current&&!s.checking)findOnline(s,true)
  },5200)
  renderSources(s)
}
const choiceKey=c=>c.entry.id+'-'+(c.language||'')
const sourcesFor=s=>[...s.local,...s.online]
const usable=(s,c)=>c.ok&&!s.failed.has(c.entry.id)
const hasVersion=(c,lang)=>(c.language||'').split(' · ')[0].split(' + ').includes(lang)
function bestSource(s,lang=''){
  const available=sourcesFor(s).filter(c=>usable(s,c))
  const versions=available.filter(c=>lang?c.language===lang||hasVersion(c,lang):false)
  const pool=lang&&versions.length?versions:available
  const score=c=>(c.entry.downloaded?200:0)+(c.entry.kind!=='Stream'?100:0)+(c.language===lang&&lang?30:0)
    +(!watch.quality?Math.min(sourceHeight(c),1080)/40:0)+(c.captions?.length?12:0)+(hasVersion(c,'Sub')?4:0)
    +(watch.quality&&c.quality===watch.quality+'p'?20:0)
  return pool.slice().sort((a,b)=>score(b)-score(a))[0]
}
function updateSaveLink(s){
  const box=$('#download-choice')
  box.querySelector('#save-video')?.remove()
  if(s.library.length||s.checking)return
  const files=s.online.filter(c=>usable(s,c)&&!c.hls&&/^[a-z0-9_-]+$/i.test(c.entry.id))
  const file=files.find(c=>choiceKey(c)===s.current)||files.find(c=>watch.language&&hasVersion(c,watch.language))||files[0]
  if(!file)return
  // Same-origin downloads use the existing, range-capable VPN relay. The browser
  // gets an opaque ID and a local filename, never the upstream URL.
  const link=document.createElement('a')
  link.id='save-video'
  link.className='button'
  link.href='/watch/'+file.entry.id
  const {title,episode,season,year}=s.spec
  const name=[title,episode?episodeCode(season,episode):year,file.language,file.quality!=='Unknown'?file.quality:''].filter(Boolean).join(' ')
  link.download=(name.replace(/[^\p{L}\p{N} ._-]+/gu,' ').replace(/\s+/g,' ').slice(0,145).replace(/^[. ]+|[. ]+$/g,'')||'Cuehouse')+'.mp4'
  link.textContent='↓ Save MP4'
  link.title=['Save to this device',file.source,file.language,file.quality].filter(Boolean).join(' · ')
  box.prepend(link)
}
function renderSources(s){
  if(!isActive(s))return
  const busy=s.pending||s.checking
  updateSaveLink(s)
  const recheck=$('#recheck')
  recheck.disabled=busy
  recheck.textContent=busy?'Checking…':'↻ Recheck'
  const rows=sourcesFor(s)
  const box=$('#server-rows'),best=bestSource(s,watch.language)
  $('#provider-checks').innerHTML=(s.checks||[]).map(c=>`<span class="${c.count?'ready':c.status==='Checking'?'pending':''}"><b>${esc(c.name)}</b> ${esc(c.status)}</span>`).join('')
  const ready=rows.filter(c=>usable(s,c)).length
  $('#source-count').textContent=busy?'Checking…':ready?ready+' available':'None available'
  if(!busy&&!ready&&!s.rechecking)$('.servers').open=true
  const categories=[...new Set(rows.map(c=>c.language||'Video'))]
  box.innerHTML=categories.map(lang=>`<div class="server-line"><strong>${esc(watchVersion(lang))}</strong><div>
    ${rows.filter(c=>(c.language||'Video')===lang).map(c=>{
      const failed=!usable(s,c)
      const hint=failed?(c.error||'Playback failed'):c.ms!=null?'Response time · '+c.ms+' ms':'Local file'
      const peers=rows.filter(row=>row.source===c.source&&row.language===c.language)
      const label=[peers.length>1?c.source+' '+(peers.indexOf(c)+1):c.source,c.entry.kind==='Stream'?'Via VPN':'',c.measured?c.measured+'p':c.quality&&c.quality!=='Unknown'?c.quality+' listed':'',failed?'Unavailable':c.ms!=null?c.ms+' ms':''].filter(Boolean)
      return `<button data-source-key="${esc(choiceKey(c))}" title="${esc(hint)}" ${failed?'disabled':''} aria-pressed="${s.current===choiceKey(c)}">
        <span>${esc(label.shift())}</span>${label.length?`<em>${esc(label.join(' · '))}</em>`:''}</button>`
    }).join('')}</div></div>`).join('')
  box.onclick=e=>{
    const b=e.target.closest('[data-source-key]')
    if(!b)return
    const c=rows.find(row=>choiceKey(row)===b.dataset.sourceKey)
    if(c&&usable(s,c)){
      watch.language=['Sub','Dub'].find(lang=>hasVersion(c,lang))||''
      if($('#watch-preference'))$('#watch-preference').value=watch.language
      playSource(s,c,s.current?playerPosition():resume(c.entry))
    }
  }
  const status=$('.server-status')
  status.textContent=s.status||(busy?'Checking video sources…':s.rechecking?'Retrying shortly…':best?
    (best.entry.kind==='Stream'?'Ready to play.':'Ready from your library.'):(s.message||'No playable source found.'))
  if(typeof watch.r.id==='number'&&!busy&&best&&watch.language&&!rows.some(c=>hasVersion(c,watch.language)&&usable(s,c))){
    status.append(' '+watch.language+' unavailable for this episode.')
  }
  if(!busy&&!s.online.some(row=>usable(s,row))){
    if(!state.streams?.sources?.length)status.insertAdjacentHTML('beforeend',' <a class="accent" href="#streaming">Add a streaming index</a>')
    else if(best&&s.message)status.append(' '+s.message)
  }
  if(s.retry){
    const replacement=bestSource(s,s.retry.language)
    if(replacement)return playSource(s,replacement,s.retry.position)
    if(!busy)s.retry=null
  }
  if(s.current)return
  const prompt=$('#stage-prompt')
  if(!prompt)return
  if(!best||s.pending){
    prompt.innerHTML=busy?'<span>Checking sources…</span>':s.rechecking?'<span>Checking for more sources…</span>':`<strong>No stream available</strong><span>See source details below or try another episode.</span>`
    return
  }
  if(s.autoplay)return playSource(s,best,resume(best.entry))
  const offset=resume(best.entry)
  prompt.innerHTML=`<button aria-label="${offset?'Resume':'Play'} ${s.spec.episode?'episode':'movie'}" id="play-best">
    <svg width="36" height="36" viewBox="0 0 36 36" fill="currentColor"><path d="M10 6Q10 3 13 5L31 16Q34 18 31 20L13 31Q10 33 10 30Z"/></svg></button>
    <strong>${offset?'Resume at '+time(offset):'Play'} · ${esc(best.source)}</strong>`
  $('#play-best').onclick=()=>playSource(s,best,offset)
}
function playSource(s,c,start,paused=false){
  if(!isActive(s))return
  clearTimeout(s.retryTimer)
  s.current=choiceKey(c)
  s.retry=null
  s.autoplay=false
  s.status=(s.failed.size?'Switching to ':'Connecting to ')+c.source+'…'
  renderSources(s)
  const next=s.next?()=>{if(isActive(s))chooseEpisode(s.next,true)}:undefined
  openPlayer(c.entry,start,{
    audio:c.audio,subtitle:c.subtitle,onNext:next,paused,
    playback:watch,source:c,session:s,
    alternatives:()=>isActive(s)?sourcesFor(s).filter(row=>usable(s,row)):[],
    onSource:(row,at,paused)=>{
      if(!isActive(s)||!usable(s,row))return
      watch.language=['Sub','Dub'].find(lang=>hasVersion(row,lang))||''
      if($('#watch-preference'))$('#watch-preference').value=watch.language
      playSource(s,row,at,paused)
    },
    subtitles:watch.r.id&&(state.languages?.sub??'en')==='en'?(refresh)=>{
      if(refresh)s.subtitleLookup=null
      const query={id:watch.r.id}
      if(s.spec.episode)Object.assign(query,{season:s.spec.season,episode:s.spec.episode})
      return s.subtitleLookup??=api('subtitles',query).catch(()=>[])
    }:null,
    onEnded:()=>{if(watch?.autoNext)next?.()},
    onPlaying:({height}={})=>{
      if(!isActive(s))return
      c.measured=height
      s.status=['Playing',c.source,watchVersion(c.language),height?height+'p':''].filter(Boolean).join(' · ')
      s.failed.delete(c.entry.id)
      s.retry=null
      renderSources(s)
    },
    onFailure:({position,message})=>{
      if(!isActive(s))return
      s.failed.add(c.entry.id)
      s.retry={position,language:c.language}
      s.status=message+' '+(s.checking?'Checking alternatives…':'No other source played.')
      renderSources(s)
    }
  })
}
