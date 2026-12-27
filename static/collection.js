'use strict'

function savedTitles(){
  return Object.values(state.collection||{}).filter(r=>
    ['All','My list',serial(r)?'Series':'Movie'].includes(filter))
}
function savedShelf(){
  const rows=savedTitles()
  if(!rows.length)return ''
  rows.sort((a,b)=>sort==='Title'?a.title.localeCompare(b.title):b.added-a.added)
  return shelf('Saved titles',rows.map(r=>{
    const link='#title?'+new URLSearchParams({show:r.id,q:r.title})
    return `<a class="card match-card" href="${esc(link)}"><span class="poster"><b>${esc(r.title)}</b>${artwork(r)}</span><strong>${esc(r.title)}</strong></a>`
  }).join(''))
}

function collectionActions(w,slot){
  const {r}=w
  if(!r.id){
    if(!r.localId)return
    const link=document.createElement('a')
    link.className='button'
    link.href=searchHash(r.title)
    link.textContent='Find more seasons'
    slot.append(link)
    const source=state.requests.find(row=>row.animeId&&row.state==='ready'&&
      normalized(row.title)===normalized(w.title)&&row.season===w.season)
    if(source){
      const bulk=document.createElement('button')
      bulk.textContent='↓ Download all'
      bulk.onclick=()=>chooseSeasons({...w,r:{id:source.animeId,title:w.title,format:'TV'}})
      slot.append(bulk)
    }
    return
  }
  state.collection??={}
  const save=document.createElement('button')
  const sync=()=>{
    const saved=!!state.collection[r.id]
    save.textContent=saved?'✓ In library':'+ Add to library'
    save.title=saved?'Remove saved title and keep downloaded files':'Save without downloading'
    save.setAttribute('aria-pressed',saved)
  }
  sync()
  save.onclick=async()=>{
    const saved=!state.collection[r.id]
    save.disabled=true
    try{
      const row=await api('collect',{id:r.id,title:r.title,poster:r.poster,movie:!serial(r),saved})
      if(saved)state.collection[r.id]=row
      else delete state.collection[r.id]
      sync()
      notify(saved?'Saved to Library':'Removed from saved titles. Downloads kept.')
    }catch(e){fail(e)}finally{save.disabled=false}
  }
  slot.append(save)
  if(!serial(r)||!w.episodes.length)return
  const bulk=document.createElement('button')
  bulk.textContent='↓ Download all'
  bulk.onclick=()=>chooseSeasons(w)
  slot.append(bulk)
}

async function seasonChoices(w){
  const r=w.r
  if(r.seasons?.length)return r.seasons.map(s=>({...s,row:r}))
  if(typeof r.id!=='number')return []
  let rows
  try{rows=await api('stream_anime',{query:w.title})}
  catch(e){
    if(!e.message.includes('two seconds'))throw e
    await new Promise(resolve=>setTimeout(resolve,2100))
    rows=await api('stream_anime',{query:w.title})
  }
  const options=new Map()
  for(const row of [r,...rows]){
    if(!serial(row)||normalized(seriesName(row.title))!==normalized(w.title))continue
    const season=seasonOf(row.title)
    const count=row.aired??(row.status==='FINISHED'?row.episodes:0)
    if(!count||options.has(season))continue
    options.set(season,{season,row,episodes:Array.from({length:Math.min(count,9999)},(_,i)=>i+1)})
  }
  return [...options.values()].sort((a,b)=>a.season-b.season)
}

async function chooseSeasons(w){
  show('<div class="inside" id="seasons"><h2>Download to server</h2><p>Checking seasons…</p></div>')
  const box=$('#seasons')
  let choices
  try{choices=await seasonChoices(w)}
  catch(e){box.querySelector('p').textContent=e.message+' Reopen to retry.';return}
  if(!box.isConnected||!modal.open)return
  const groups=choices.filter(s=>s.episodes.length).map(s=>{
    const missing=s.episodes.filter(n=>!items.some(e=>normalized(e.title)===normalized(w.title)&&
      e.episode?.toUpperCase()===episodeCode(s.season,n)))
    return {...s,missing}
  })
  box.innerHTML=`<h2>Download to server</h2><strong>${esc(w.title)}</strong>
    <label><input type="checkbox" id="every-season" checked> All available seasons</label>
    ${groups.map((s,i)=>`<label><input type="checkbox" value="${i}" ${s.missing.length?'checked':'disabled'}> Season ${s.season} · ${s.missing.length} of ${s.episodes.length} left</label>`).join('')}
    <p>${groups.length?'Existing files are skipped. Unavailable episodes stay in the queue and retry every 15 minutes.':'No aired seasons found.'}</p>
    <button class="primary" id="start-batch"></button> <a class="accent" href="#queue">View queue</a>`
  const all=$('#every-season'),go=$('#start-batch')
  const checks=[...box.querySelectorAll('input[value]:enabled')]
  const selected=()=>checks.filter(c=>c.checked).map(c=>groups[Number(c.value)])
  function update(){
    const count=selected().reduce((n,s)=>n+s.missing.length,0)
    all.checked=selected().length===checks.length
    all.indeterminate=!!count&&!all.checked
    go.textContent=count?'Download '+count+' episode'+(count===1?'':'s'):'No episodes selected'
    go.disabled=!count
  }
  all.onchange=()=>{checks.forEach(c=>c.checked=all.checked);update()}
  checks.forEach(c=>c.onchange=update)
  update()
  go.onclick=async()=>{
    const todo=selected()
    box.querySelectorAll('input,button').forEach(el=>el.disabled=true)
    let processed=0
    try{
      for(const s of todo){
        for(let i=0;i<s.missing.length;i+=100){
          go.textContent='Queueing season '+s.season+'…'
          const result=await api('batch',{title:w.title,season:s.season,episodes:s.missing.slice(i,i+100),
            animeId:typeof s.row.id==='number'?s.row.id:undefined,seriesYear:s.row.year||undefined})
          processed+=result.count
        }
      }
      if(box.isConnected)modal.close()
      location.hash='queue'
      notify(processed+' episodes checked. Existing requests kept.')
    }catch(e){
      const message=processed+' processed. '+e.message+' Check Queue before retrying.'
      if(box.isConnected)box.querySelector('p').textContent=message
      else notify(message)
    }
  }
}
