'use strict'

// The information page is addressable independently of the player. Back restores
// the selected episode without starting playback or performing a download.
function openOverview(w){
  history.pushState({player:location.hash},'','#title?'+w.params)
  window.onhashchange()
}
function leaveOverview(){
  if(history.state?.player)history.back()
  else if(watch?.r.localId)location.hash='library'
  else if(watch)location.replace('#watch?'+watch.params)
}
window.addEventListener('keydown',event=>{
  if(page()==='title'&&event.key==='Escape'&&!modal.open&&!theater.open&&event.target.tagName!=='SELECT'){
    event.preventDefault()
    leaveOverview()
  }
})
function playFromTitle(w,n){
  if(watch!==w)return
  const p=new URLSearchParams(w.params)
  if(n){p.set('s',w.season);p.set('ep',n)}
  history.pushState({playTitle:true},'','#watch?'+p)
  window.onhashchange()
}
const titleArt=path=>/^\/title-art\/[a-f0-9]{32}$/.test(path)?path:''
async function titleMetadata(w){
  const {r}=w
  let id=r.id
  if(!id&&r.localId){
    const rows=await api('screen',{query:r.title})
    const matches=rows.filter(row=>row.format==='SERIES'&&normalized(row.title)===normalized(r.title)&&
      (!r.year||Number(r.year)===row.year))
    if(matches.length!==1)return {}
    id=matches[0].id
  }
  return id?api('title_info',{id}):{}
}
function titleCredits(w,info){
  const {r}=w
  const photo=titleArt(info.backdrop)
  if(photo)$('#title-scenery').innerHTML=`<img class="scenery" src="${photo}" alt="">`
  const locationName=info.country==='JP'?'Japan':info.country
  $('#title-meta').textContent=[showInfo(r),info.runtime,locationName,info.rating].filter(Boolean).join('   ·   ')
  const desc=$('#title-copy')
  desc.textContent=info.synopsis||r.synopsis||''
  const more=$('#title-more')
  requestAnimationFrame(()=>{
    if(!desc.isConnected)return
    more.hidden=desc.scrollHeight<=desc.clientHeight+1
    more.onclick=()=>{
      const expanded=desc.classList.toggle('unfolded')
      more.setAttribute('aria-expanded',String(expanded))
      more.textContent=expanded?'Show less':'Read more'
    }
  })
  $('#title-crew').innerHTML=[['Directed by',info.directors],['Studio',info.studios]].filter(([,names])=>names?.length)
    .map(([label,names])=>`<div><dt>${label}</dt><dd>${esc(names.join(', '))}</dd></div>`).join('')
  const cast=$('#title-cast')
  if(!info.cast?.length){cast.hidden=true;return}
  const credit=info.castCredit==='TVmaze'?'<a href="https://www.tvmaze.com/" rel="noreferrer" target="_blank">Cast via TVmaze</a>':''
  cast.innerHTML=`<div class="title-head"><h2>${info.castCredit==='AniList'?'Voice cast':'Cast'}</h2>${credit}
    <div class="cast-controls"><button aria-label="Previous cast members">‹</button><button aria-label="More cast members">›</button></div></div>
    <ul class="people">${info.cast.map(({name,role,photo})=>{
      const initials=name.split(/\s+/).slice(0,2).map(n=>Array.from(n)[0]).join('')
      return `<li><div class="portrait"><span aria-hidden="true">${esc(initials)}</span>
        ${titleArt(photo)?`<img loading="lazy" src="${photo}" alt="">`:''}</div>
        <strong>${esc(name)}</strong><span>${esc(role)}</span></li>`
    }).join('')}</ul>`
  const rail=$('.people'),controls=$('.cast-controls')
  const sync=()=>{
    controls.hidden=rail.scrollWidth<=rail.clientWidth+2
    controls.firstElementChild.disabled=rail.scrollLeft<2
    controls.lastElementChild.disabled=rail.scrollWidth-rail.clientWidth-rail.scrollLeft<2
  }
  for(const [index,b] of Array.from(controls.children).entries()){
    b.onclick=()=>rail.scrollBy({left:(index?1:-1)*rail.clientWidth*.8,behavior:matchMedia('(prefers-reduced-motion: reduce)').matches?'instant':'smooth'})
  }
  rail.onscroll=sync
  w.railObserver?.disconnect()
  w.railObserver=new ResizeObserver(sync)
  w.railObserver.observe(rail)
  sync()
}
function titleEpisodes(w){
  const box=$('#title-list')
  if(!box)return
  const offset=Number($('#title-range')?.value||0)
  box.innerHTML=w.episodes.slice(offset,offset+sliceSize).map(n=>{
    const local=w.local.find(e=>Number(/E(\d+)$/i.exec(e.episode)?.[1])===n)
    const status=!local?'':historyFor(local).done?'Watched':resume(local)?'Resume':'In library'
    const playLocal=w.r.localId&&local?`data-action="play" data-id="${esc(local.id)}"`:''
    return `<li><button ${playLocal} data-title-episode="${n}" ${n===w.ep?'aria-current="true"':''}>
      <b>${String(n).padStart(2,'0')}</b><span>${esc(episodeName(w,n)||'Episode '+n)}${status?`<em>${status}</em>`:''}</span>
      <svg width="16" height="16" viewBox="0 0 16 16" fill="currentColor" aria-hidden="true"><path d="M4 2L14 8 4 14Z"/></svg></button></li>`
  }).join('')
}
function renderTitle(w){
  const {r,season,ep,episodes}=w, series=serial(r)
  const local=r.localId?item(r.localId):null
  const art=local?image(local):artwork(r)
  const hero=local?image(local,true):art
  const selected=w.local.find(e=>!series||Number(/E(\d+)$/i.exec(e.episode)?.[1])===ep)
  const start=selected&&resume(selected)?'Resume':'Play'
  const count=episodes.length
  const seasonMenu=r.seasons?.length>1?`<select id="title-season" aria-label="Season">${r.seasons.map(s=>
    `<option value="${s.season}" ${s.season===season?'selected':''}>Season ${s.season}</option>`).join('')}</select>`:''
  const ranges=count>sliceSize?`<select id="title-range" aria-label="Episode range">${Array.from({length:Math.ceil(count/sliceSize)},(_,i)=>{
    const k=i*sliceSize,end=Math.min(count,k+sliceSize)
    return `<option value="${k}" ${episodes.slice(k,end).includes(ep)?'selected':''}>${episodes[k]} – ${episodes[end-1]}</option>`
  }).join('')}</select>`:''
  main.innerHTML=`<article class="title-view">
    <div class="title-hero">
      <div id="title-scenery">${hero}</div>
      <button id="title-return"><span aria-hidden="true">←</span> ${local&&!history.state?.player?'Library':'Back to player'}</button>
      <div class="title-layout">
        ${art?`<div class="cover">${art}</div>`:''}
        <div class="title-story">
          <div class="title-tags">${r.score?`<strong>★ ${(r.score/10).toFixed(1)}</strong>`:''}${esc((r.genres||[]).slice(0,4).join('   /   '))}</div>
          <h1>${esc(r.title)}</h1>
          <div id="title-meta">${esc(showInfo(r))}</div>
          <p id="title-copy">${esc(r.synopsis)}</p><button hidden id="title-more" aria-expanded="false" aria-controls="title-copy">Read more</button>
          <dl id="title-crew"></dl>
          <div class="title-actions">
            ${ep||!series?`<button class="primary" id="title-play"><span aria-hidden="true">▶</span> ${start}${series?' episode '+ep:''}</button>`:''}
            ${count?'<a class="button" id="browse-episodes" href="#title-episodes">Episodes ↓</a>':''}
            ${local?button(state.saved[local.id]?'✓ In my list':'+ My list','save',local.id)+button('Follow season','prefill',local.id)+button(historyFor(local).done?'Mark unwatched':'Mark watched','mark',local.id):''}
          </div>
          ${r.nextAt&&r.nextEpisode?`<div class="title-air">Episode ${esc(r.nextEpisode)} airs ${esc(date(r.nextAt))}</div>`:''}
        </div>
      </div>
    </div>
    <section id="title-cast" aria-live="polite"><p role="status">Loading cast…</p></section>
    ${series?`<section id="title-episodes" tabindex="-1">
      <div class="title-head"><h2>Episodes <span>${count||''}</span></h2>${seasonMenu}${ranges}</div>
      ${count?'<ol id="title-list"></ol>':'<p>No episodes listed yet.</p>'}
    </section>`:''}
  </article>`
  $('#title-return').onclick=leaveOverview
  if($('#title-play'))$('#title-play').onclick=()=>playFromTitle(w,ep)
  if(count){
    $('#browse-episodes').onclick=event=>{
      event.preventDefault()
      $('#title-episodes').focus({preventScroll:true})
      $('#title-episodes').scrollIntoView({block:'start'})
    }
    $('#title-list').onclick=event=>{
      const b=event.target.closest('[data-title-episode]')
      if(b&&!b.dataset.action)playFromTitle(w,Number(b.dataset.titleEpisode))
    }
    if(ranges)$('#title-range').onchange=()=>titleEpisodes(w)
    titleEpisodes(w)
  }
  if(seasonMenu)$('#title-season').onchange=event=>{
    const s=Number(event.target.value)
    w.params.set('s',s)
    w.params.delete('ep')
    history.replaceState(history.state,'','#title?'+w.params)
    displaySeason(s)
    $('#title-episodes').scrollIntoView({block:'start'})
  }
  w.info??=titleMetadata(w).catch(()=>({}))
  w.info.then(info=>{if(watch===w)titleCredits(w,info)})
}
