'use strict'

function streamCards(rows){
  return `<div class="stream-cards">${rows.map(row=>{
    const progress=resume(row)
    return `<button class="stream-card" data-stream="play" data-id="${esc(row.id)}">
      <span class="stream-triangle" aria-hidden="true"></span>
      <span><strong>${esc(row.title)}</strong>
      <span class="soft">${esc(progress?'Resume '+time(progress):'Play')} · ${esc(row.source)}</span></span>
    </button>`
  }).join('')}</div>`
}

function streamingMatches(query){
  const term=query.trim().toLowerCase()
  if(!term)return ''
  const matches=(state.streams?.items||[]).filter(row=>(row.title+' '+row.source).toLowerCase().includes(term))
  return matches.length?section('Streaming',streamCards(matches),'<a href="#streaming">All streams →</a>'):''
}

function streamCollection(){
  const {items=[],sources=[]}=state.streams||{}
  if(!sources.length)return ''
  return `${streamCards(items)}
    <details class="stream-manage">
      <summary>Manage stream sources · ${sources.length}</summary>
      ${sources.map(s=>`<div class="line" data-source="${esc(s.id)}">
        <div><strong>${esc(s.name)}</strong><p>${s.kind==='feed'?esc(s.count)+(s.count===1?' video':' videos')+' · RSS or Atom':'Direct MP4'}</p>
          ${s.error?`<p class="warning">${esc(s.error)}</p>`:''}
        </div>
        <div class="actions">
          ${s.kind==='feed'?'<button data-stream="refresh">Refresh</button>':''}
          <button data-stream="remove" class="plain">Remove</button>
          <button data-stream="confirm" hidden>Confirm removal</button>
          <button data-stream="keep" class="plain" hidden>Keep</button>
        </div>
      </div>`).join('')}
    </details>`
}

function streaming(){
  return `<section id="streaming">
    <div class="heading">
      <div>
        <div class="byline"><small>Watch online</small><span id="stream-vpn" role="status">${statusPill('Checking VPN','pending')}</span></div>
        <h1>Streaming</h1>
        <p>Play MP4 links and video feeds only through your home VPN.</p>
      </div>
      <div class="actions">
        <button data-stream="sample" title="Play a short flower video from MDN through the VPN">Test playback</button>
        <button class="primary" data-stream="add" aria-controls="stream-add" aria-expanded="false">＋ Add stream</button>
      </div>
    </div>
    <form id="stream-add" class="stack" autocomplete="off" hidden>
      <div class="pair">
        <label>Name<input required name="name" maxlength="64" placeholder="My films"></label>
        <label>Format<select name="kind"><option value="video">Direct MP4 link</option><option value="feed">RSS or Atom video feed</option></select></label>
      </div>
      <label>HTTPS address<input name="url" required type="url" maxlength="4096" spellcheck="false" placeholder="https://…" autocomplete="off"></label>
      <p class="hint">Use a link ending in .mp4 or a feed with MP4 files on the same host. Provider watch pages won’t play here.</p>
      <p class="feedback warning" role="alert"></p>
      <div class="actions"><button class="primary">Save stream</button><button type="button" data-stream="cancel">Cancel</button></div>
    </form>
    <div id="stream-collection">${streamCollection()}</div>
    <div class="stream-lookup">
      <div>
        <h2>Where to watch anime</h2>
        <p>Look up episode listings on AniList. Access varies by region and subscription.</p>
      </div>
      <form id="stream-anime" role="search">
        <input name="query" aria-label="Anime title" type="search" required minlength="2" maxlength="120" placeholder="Search by anime title">
        <button>Find providers</button>
      </form>
      <div id="stream-results" aria-live="polite"></div>
    </div>
    <div class="stream-sites">
      <div class="heading">
        <div><h2>Streaming sites</h2><p>A page can respond over the VPN even when playback is unavailable.</p></div>
        <button data-stream="check">Check sites</button>
      </div>
      <p id="stream-report" role="status"></p>
      <div id="stream-directory"></div>
    </div>
  </section>`
}

function streamReport(root,data){
  root.querySelector('#stream-vpn').innerHTML=data.vpn?statusPill('VPN connected','positive'):statusPill('VPN unavailable','warning')
  const sites=data.sites||[]
  const when=data.checked?'Last checked '+date(data.checked):'No checks yet.'
  root.querySelector('#stream-report').textContent=data.vpn?when:'Check the home VPN and try again. '+when
  const labels={
    responded:['Responded','positive'],restricted:['Restricted','warning'],redirect:['Redirect','pending'],
    unavailable:['Unavailable','warning'],untested:['Unchecked','quiet']
  }
  root.querySelector('#stream-directory').innerHTML=['Anime','Movies'].map(kind=>{
    const group=sites.filter(s=>s.kind===kind)
    if(!group.length)return ''
    const count=group.filter(s=>s.status==='responded').length
    return `<article><div class="heading"><h3>${kind}</h3><span class="soft">${data.checked?count+' of '+group.length+' responded':group.length+' sites'}</span></div>
      ${group.map(s=>{
        const lines=[s.domain,s.code?'HTTP '+s.code:'',s.ms!=null?s.ms+' ms':''].filter(Boolean)
        return `<div class="stream-site">
          <div><strong>${esc(s.name)}</strong><p>${esc(lines.join(' · '))}</p></div>
          ${statusPill(...(labels[s.status]||labels.untested))}
        </div>`
      }).join('')}</article>`
  }).join('')
}

function streamProviders(rows){
  if(!rows.length)return '<p>No matches found. Try another title.</p>'
  return rows.map(row=>{
    const providers=row.providers.map(p=>`<span>${esc(p.name)} · ${esc(p.count)} ${p.count===1?'episode':'episodes'}</span>`).join('')
    return `<div class="line"><strong>${esc([row.title,row.year].filter(Boolean).join(' · '))}</strong>
      <div class="stream-providers">${providers||'No provider listed'}</div></div>`
  }).join('')
}

async function initStreaming(){
  const root=$('#streaming')
  const add=root.querySelector('#stream-add')
  const opener=root.querySelector('[data-stream=add]')
  const check=root.querySelector('[data-stream=check]')
  const collection=root.querySelector('#stream-collection')
  const report=root.querySelector('#stream-report')
  function adding(open){
    add.hidden=!open
    opener.setAttribute('aria-expanded',String(open))
    if(open)add.elements.namedItem('name').focus()
    else{
      add.reset()
      add.querySelector('[role=alert]').textContent=''
      if(!opener.disabled)opener.focus({preventScroll:true})
    }
  }
  async function update(){
    const streams=await api('streams')
    if(!root.isConnected)return
    state.streams=streams
    collection.innerHTML=streamCollection()
  }
  async function checkSites(run){
    check.disabled=true
    if(run)report.textContent='Checking sites over the VPN…'
    try{
      streamReport(root,await api(run?'stream_check':'stream_status',run?{}:undefined))
    }catch(e){
      root.querySelector('#stream-vpn').innerHTML=statusPill('VPN unverified','warning')
      report.textContent=e.message
    }finally{check.disabled=false}
  }
  root.onsubmit=async ev=>{
    ev.preventDefault()
    ev.stopPropagation()
    const form=ev.target
    const submit=form.querySelector('button')
    if(submit.disabled)return
    const save=form===add
    const message=save?form.querySelector('[role=alert]'):root.querySelector('#stream-results')
    const data=Object.fromEntries(new FormData(form))
    message.textContent=save?'':'Looking up providers…'
    submit.disabled=true
    if(save)opener.disabled=add.querySelector('[data-stream=cancel]').disabled=true
    try{
      if(save){
        await api('stream_add',data)
        opener.disabled=false
        adding(false)
        await update()
      }else{
        const results=await api('stream_anime',{query:data.query.trim()})
        message.innerHTML=streamProviders(results)
      }
    }catch(e){
      if(save&&add.hidden)notify(e.message)
      else message.textContent=e.message
    }finally{
      submit.disabled=false
      if(save)opener.disabled=add.querySelector('[data-stream=cancel]').disabled=false
    }
  }
  root.onclick=async ev=>{
    const b=ev.target.closest('[data-stream]')
    if(!b||b.disabled)return
    const action=b.dataset.stream
    if(action==='sample')return openPlayer({id:'sample',kind:'Stream',title:'VPN test · MDN flower clip',episode:''},0)
    if(action==='check')return checkSites(true)
    if(action==='add'||action==='cancel')return adding(action==='add'&&add.hidden)
    const source=b.closest('[data-source]')
    if(!source)return
    if(action==='remove'||action==='keep'){
      for(const button of source.querySelectorAll('button')){
        const confirm=['confirm','keep'].includes(button.dataset.stream)
        button.hidden=confirm!==(action==='remove')
      }
      source.querySelector('button:not([hidden])').focus()
      return
    }
    if(!['confirm','refresh'].includes(action))return
    b.disabled=true
    try{
      await api(action==='confirm'?'stream_remove':'stream_refresh',{id:source.dataset.source})
      await update()
      const details=collection.querySelector('details')
      if(details)details.open=true
    }catch(e){notify(e.message)}
    finally{b.disabled=false}
  }
  await checkSites(false)
}

// The same play button is available in both Streaming and global search.
document.addEventListener('click',ev=>{
  const b=ev.target.closest('[data-stream=play]')
  if(!b)return
  const entry=state.streams.items.find(row=>row.id===b.dataset.id)
  if(entry)openPlayer(entry,resume(entry))
})

document.addEventListener('close',ev=>{
  if(ev.target.id!=='theater')return
  const matches=$('#local .stream-cards')
  if(matches){
    const query=$('#find input').value.trim().toLowerCase()
    matches.closest('section').outerHTML=streamingMatches(query)
  }
},true)
