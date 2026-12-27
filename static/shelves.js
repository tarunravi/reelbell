'use strict'
const glyphs={
  back:'M15 5l-7 7 7 7', forward:'M9 5l7 7-7 7',
  info:'M12 2a10 10 0 1 0 .01 0M12 11v5m0-9v.1',
  play:'M5 3.7Q5 2 6.5 2.8L21 11q1.7 1 0 2L6.5 21.2Q5 22 5 20.3Z',
  stack:'M3 6h18M3 12h12M3 18h8M18 13l5 3-5 3Z'
}
function glyph(name){
  return `<svg aria-hidden="true" width="20" height="20" viewBox="0 0 24 24" stroke="currentColor"
    stroke-linejoin="round" stroke-linecap="round" stroke-width="${name==='play'?0:2}" fill="${name==='play'?'currentColor':'none'}"><path d="${glyphs[name]}"/></svg>`
}
const turn=(direction,label,attr)=>`<button class="turn" ${attr}="${direction}" aria-label="${esc(label)}">${glyph(direction)}</button>`
function shelf(name,inner,wide=false){
  const controls=`<div class="shelf-nav">${turn('back','Previous in '+name,'data-slide')}${turn('forward','More in '+name,'data-slide')}</div>`
  return section(name,`<div class="rail${wide?' landscapes':''}">${inner}</div>`,controls)
}
function landscape(e){
  const h=historyFor(e)
  const left=Math.ceil(Math.max(0,h.duration-h.position)/60)
  return `<button class="card" data-action="play" data-id="${esc(e.id)}" aria-label="Resume ${esc(e.title)} ${esc(e.episode||'')}">
    <span class="poster">${image(e,true)}<span class="replay">${glyph('play')}</span><i>${left} min left</i><progress max="${h.duration}" value="${h.position}"></progress></span>
    <strong>${esc(e.title)}</strong><span class="soft">${esc(meta(e))}</span></button>`
}
function rail(title,rows,wide=false){
  return rows.length?shelf(title,rows.slice(0,24).map(wide?landscape:card).join(''),wide):''
}
let spotlights=[],spot=0
function spotlight(){
  const e=spotlights[spot]
  if(!e&&!Object.keys(charts).some(chartEnabled))return '<section><h1>Browse titles</h1><a class="button" href="#discover">Discover</a></section>'
  if(!e)return `<section id="premiere" class="hero" aria-label="Featured titles"><div class="copy"><small role="status">Loading the charts…</small></div></section>`
  const at=resume(e), series=e.kind==='Series'
  const title=String(e.title)
  return `<section class="hero" aria-label="Featured in your library">
    ${image(e,true)}
    <div class="copy">
      <small>${at?'Continue watching':historyFor(e).done?'Watch again':'In your library'}</small>
      <h1 class="${title.length>31?'long':''}">${esc(title)}</h1>
      <strong>${esc(meta(e))}</strong>
      ${e.overview?`<p>${esc(e.overview)}</p>`:''}
      ${at?`<div class="elapsed"><progress value="${at}" max="${historyFor(e).duration}"></progress>${Math.max(1,Math.ceil((historyFor(e).duration-at)/60))} min left</div>`:''}
      <div class="actions">
        <button class="primary" data-action="play" data-id="${esc(e.id)}">${glyph('play')}${at?'Resume':'Play now'}</button>
        <button data-action="${series?'watch-local':'detail'}" data-id="${esc(e.id)}">${glyph(series?'stack':'info')}${series?'Episodes':'Details'}</button>
      </div>
    </div>
    ${spotlights.length>1?`<div class="spot-nav">
      ${turn('back','Previous feature','data-spot')}
      ${spotlights.map((row,i)=>`<button aria-label="${esc(row.title)}" aria-pressed="${i===spot}" data-spot="${i}"></button>`).join('')}
      ${turn('forward','Next feature','data-spot')}
    </div>`:''}
  </section>`
}
function home(){
  const watching=items.filter(resume).sort((a,b)=>historyFor(b).updated-historyFor(a).updated)
  const newest=unique(items)
  spotlights=unique([...new Set([...watching,...items.filter(e=>!historyFor(e).done),...newest])]).slice(0,5)
  spot=0
  const alerts=state.recent.filter(r=>r.following)
  return spotlight()+
    rail('Continue watching',watching,true)+
    (!watching.length?rail('Recently added',newest):'')+
    homeCharts()+
    rail('My list',items.filter(e=>state.saved[e.id]).sort((a,b)=>state.saved[b.id]-state.saved[a.id]))+
    (watching.length?rail('Recently added',newest):'')+
    rail('Watch again',unique(items.filter(e=>historyFor(e).done)))+
    (alerts.length?section('From your follows',releases(alerts.slice(0,3)),'<a href="#discover">All releases →</a>'):'')
}
function categoryTabs(){
  return `<div class="actions categories">${Object.entries({all:'All',anime:'Anime',series:'TV shows',movie:'Movies'}).map(([key,name])=>
    `<button data-category="${key}" aria-pressed="${key==='all'}">${name}</button>`).join('')}</div>`
}
function chartEmpty(kind){
  return page()==='discover'?section(charts[kind],'<p>Titles unavailable right now. <a class="accent" href="#streaming">Check online video</a></p>'):section(charts[kind],'<p>Chart unavailable. <a href="#connections">Check connection</a></p>')
}
document.addEventListener('click',ev=>{
  const b=ev.target.closest('button')
  if(!b)return
  const {slide,spot:target,category}=b.dataset
  if(slide){
    const track=b.closest('section').querySelector('.rail')
    const step=track.children[1]?.offsetLeft-track.children[0].offsetLeft||track.clientWidth
    const distance=Math.max(1,Math.floor(track.clientWidth/step)-1)*step
    track.scrollBy({left:slide==='back'?-distance:distance,behavior:matchMedia('(prefers-reduced-motion: reduce)').matches?'instant':'smooth'})
  }
  if(target && spotlights.length){
    const n=spotlights.length
    spot=target==='back'?(spot+n-1)%n:target==='forward'?(spot+1)%n:Number(target)
    $('.hero').outerHTML=spotlight()
    if(ev.detail===0)$(`[data-spot="${target}"]`).focus({preventScroll:true})
  }
  if(category){
    for(const el of document.querySelectorAll('[data-category]'))el.setAttribute('aria-pressed',el===b)
    for(const el of document.querySelectorAll('.chart'))el.hidden=category!=='all'&&el.id!=='chart-'+category
  }
})
// Only offer paging controls when a shelf really overflows.
function alignShelves(){
  for(const track of document.querySelectorAll('main section>.rail')){
    const controls=track.parentElement.querySelector('.shelf-nav')
    if(!controls)continue
    controls.hidden=track.scrollWidth<=track.clientWidth+1
    controls.firstElementChild.disabled=track.scrollLeft<2
    controls.lastElementChild.disabled=track.scrollLeft+track.clientWidth>=track.scrollWidth-2
  }
}
window.addEventListener('DOMContentLoaded',()=>{
  new MutationObserver(alignShelves).observe($('main'),{childList:true,subtree:true})
  $('main').addEventListener('scroll',ev=>{if(ev.target.matches('.rail'))alignShelves()},true)
  window.addEventListener('resize',alignShelves)
})
