'use strict'

function featureLane(home,kind,rows){
  const scene=$('#premiere')
  if(!scene||!home.isConnected)return
  const lanes=home.lanes??={}
  lanes[kind]=rows.slice(0,3)
  const picks=['movie','series','anime'].flatMap(key=>(lanes[key]||[]).map((row,i)=>({row,kind:key,rank:row.chartRank||i+1})))
    .sort((a,b)=>a.rank-b.rank)
  if(!picks.length){
    if(Object.keys(lanes).length===home.querySelectorAll('.chart').length)scene.innerHTML='<div class="copy"><h1>Charts unavailable</h1><a class="button primary" href="#discover">Explore titles</a></div>'
    return
  }
  function show(pick){
    const {row:r,rank,kind}=pick
    home.pick=pick
    const label={movie:'Movies',series:'TV shows',anime:'Anime'}[kind]
    const metadata=[showInfo(r),...(r.genres||[]).slice(0,3)].filter(Boolean)
    scene.innerHTML=`${artwork(r)}<div class="copy">
      <small>${label} &nbsp; / &nbsp; No. ${rank} this ${$('.chart-period [aria-pressed=true]').dataset.days==='7'?'week':'month'}</small>
      <h1 class="${r.title.length>25?'long':''}">${esc(r.title)}</h1>
      <strong>${esc(metadata.join('   ·   '))}</strong>
      <p>${esc(r.synopsis||'')}</p>
      <div class="actions"><button class="primary" data-feature-play>▶ &nbsp; Play</button>
      <a class="button" href="#title?${esc(new URLSearchParams({q:r.title,show:r.id}).toString())}">More info</a></div>
      </div><div class="feature-nav"><button aria-label="Previous feature">‹</button><span></span><button aria-label="Next feature">›</button></div>`
    scene.querySelector('[data-feature-play]').onclick=()=>{
      history.pushState({playTitle:true},'','#watch?'+new URLSearchParams({q:r.title,show:r.id}))
      window.onhashchange()
    }
    if(state.splitChecks)api('title_info',{id:r.id}).then(info=>{
      const url=titleArt(info.backdrop)
      if(!url||home.pick!==pick||!home.isConnected)return
      const img=new Image()
      img.alt=''
      img.onload=()=>{
        if(home.pick!==pick||!home.isConnected)return
        scene.querySelector('img')?.remove()
        scene.prepend(img)
        img.className='wide'
      }
      img.src=url
    }).catch(()=>{})
    bind()
  }
  function bind(){
    const i=picks.findIndex(p=>p.row===home.pick.row)
    const nav=scene.querySelector('.feature-nav')
    nav.hidden=picks.length<2
    nav.children[1].textContent=(i+1)+' / '+picks.length
    nav.firstChild.onclick=()=>show(picks[(i+picks.length-1)%picks.length])
    nav.lastChild.onclick=()=>show(picks[(i+1)%picks.length])
  }
  if(home.pick)bind()
  else show(picks[0])
}

function watchVersion(label=''){
  if(typeof watch?.r.id==='number')return versionLabel(label)
  const [mode,language='English']=versionLabel(label).split(' · ')
  return ({Dub:language+' audio',Sub:language+' captions','Sub + Dub':language+' audio & captions'})[mode]||versionLabel(label)
}

async function checkProviders(s,payload){
  const providers=state.streams.sources.filter(row=>row.kind==='index')
  providers.push({id:'archive',name:'Archive search'})
  if(state.streams.items?.length)providers.unshift({id:'feeds',name:'Video feeds'})
  s.checks=providers.map(row=>({...row,status:'Checking'}))
  s.online=[]
  renderSources(s)
  await Promise.all(s.checks.map(async check=>{
    const code=/ · ([A-Z]{2})$/.exec(check.name)?.[1]?.toLowerCase()
    if(code&&!Object.values(state.languages||{}).includes(code)){
      check.status='Skipped · language'
      renderSources(s)
      return
    }
    try{
      const request={...payload,index:check.id}
      if(check.id==='archive'&&s.spec.seriesYear)request.year=s.spec.seriesYear
      const data=await api('stream_choices',request)
      if(!isActive(s))return
      check.count=data.rows.filter(row=>row.ok).length
      check.status=check.count?check.count+' ready':data.rows.length?'Failed':(data.message||'No matches').replace(check.name+' · ','')
      for(const entry of data.rows){
        if(!s.online.some(row=>row.entry.id===entry.id))s.online.push({...entry,entry})
      }
    }catch(e){check.status=e.message}
    renderSources(s)
  }))
  return {rows:s.online,message:s.online.length?'':'No matching streams from these providers.'}
}
