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
  return matches.length?section('Streaming',streamCards(matches),'<a href="#streaming">Manage →</a>'):''
}

function streamCollection(){
  const {items=[],sources=[]}=state.streams||{}
  if(!sources.length)return ''
  return `${streamCards(items)}
    <details class="stream-manage">
      <summary>Manage stream sources · ${sources.length}</summary>
      ${sources.map(s=>`<div class="line" data-source="${esc(s.id)}">
        <div><strong>${esc(s.name)}</strong><p>${s.kind==='archive'?esc(s.count)+' episodes · Internet Archive':s.kind==='feed'?esc(s.count)+(s.count===1?' video':' videos')+' · RSS or Atom':s.kind==='index'?'Streaming index · on demand':s.kind==='hls'?'HLS playlist':'Direct MP4'}</p>
          ${s.error?`<p class="warning">${esc(s.error)}</p>`:''}
        </div>
        <div class="actions">
          ${['feed','archive'].includes(s.kind)?'<button data-stream="refresh">Refresh</button>':''}
          <button data-stream="remove" class="plain">Remove</button>
          <button data-stream="confirm" hidden>Confirm removal</button>
          <button data-stream="keep" class="plain" hidden>Keep</button>
        </div>
      </div>`).join('')}
    </details>`
}

const streamLanguages={en:'English',es:'Spanish',pt:'Portuguese',fr:'French',de:'German',it:'Italian',ja:'Japanese',ko:'Korean',zh:'Chinese',hi:'Hindi',ru:'Russian',ar:'Arabic',ta:'Tamil',te:'Telugu',off:'Off'}
function languageField(key,label){
  const value=state.languages?.[key]??'en'
  return `<label>${label}<select name="${key}">${Object.entries(streamLanguages).map(([code,name])=>
    `<option value="${code}" ${code===value?'selected':''}>${name}</option>`).join('')}</select></label>`
}
function streaming(){
  return `<section id="streaming">
    <div class="heading">
      <div>
        <div class="byline"><small>Watch online</small><span id="stream-vpn" role="status">${statusPill('Checking VPN','pending')}</span></div>
        <h1>Online video</h1>
        <p>Online video and subtitles play inside Cuehouse through the server VPN. Playback stops if the VPN is unavailable. Cuehouse searches Internet Archive by title through the VPN alongside your configured sources.</p>
      </div>
      <div class="actions">
        <button data-stream="sample" title="Test the player with a short video">Test playback</button>
        <button class="primary" data-stream="add" aria-controls="stream-add" aria-expanded="false">＋ Add stream</button>
      </div>
    </div>
    <form id="stream-languages" class="stack">
      <h2>Stream languages</h2>
      <p class="hint">For everyone on this server. Only check videos labeled with either language. Unlabeled videos are skipped.</p>
      <div class="pair">${languageField('sub','Subtitles')}${languageField('dub','Dubbed audio')}</div>
      <div class="actions"><button class="primary">Save languages</button><span role="status"></span></div>
    </form>
    <form id="stream-add" class="stack" autocomplete="off" hidden>
      <div class="pair">
        <label>Name<input required name="name" maxlength="64" placeholder="My films"></label>
        <label>Format<select name="kind"><option value="video">Direct MP4 link</option><option value="hls">HLS playlist</option><option value="feed">RSS or Atom video feed</option><option value="archive">Internet Archive series</option><option value="index">Streaming index (Stremio)</option></select></label>
      </div>
      <label>HTTPS address<input name="url" required type="url" maxlength="4096" spellcheck="false" placeholder="https://…" autocomplete="off"></label>
      <p class="hint">For Archive series, use an archive.org/details/ item page with numbered English MP4 episodes. Otherwise use a direct .mp4 or .m3u8, a same-host MP4 feed or an HTTPS index ending in /manifest.json. Name episodes like “Orbit S01E02 English Sub”. Indexes can return MP4 or HLS. They receive title IDs when you open the watch page.</p>
      <p class="feedback warning" role="alert"></p>
      <div class="actions"><button class="primary">Save stream</button><button type="button" data-stream="cancel">Cancel</button></div>
    </form>
    <div id="stream-collection">${streamCollection()}</div>
    <div class="stream-sites">
      <div class="heading">
        <div><h2>Streaming sites</h2>
          <p>Check which sites respond. Playback availability depends on the title.</p>
        </div>
        <div class="actions">
          <input id="site-filter" type="search" aria-label="Filter streaming sites" placeholder="Filter sites" autocomplete="off">
          <button data-stream="check">Check sites</button>
        </div>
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
  root.querySelector('#stream-report').textContent=!data.vpn?'Check the home VPN and try again.':
    data.directory_error?'Check the site list on the server.':sites.length?when:'No sites configured.'
  const filter=root.querySelector('#site-filter')
  filter.disabled=!sites.length
  const render=()=>renderSites(root,sites,data.checked,filter.value.trim().toLowerCase())
  filter.oninput=render
  render()
}

function renderSites(root,sites,checked,query){
  const labels={
    responded:['Responded','positive'],restricted:['Restricted','warning'],redirect:['Redirect','pending'],
    timeout:['Timed out','warning'],unavailable:['Unavailable','warning'],untested:['Unchecked','quiet']
  }
  root.querySelector('#stream-directory').innerHTML=['Anime','Movies'].map(kind=>{
    const group=sites.filter(s=>s.kind===kind && [s.name,s.domain,s.kind].join(' ').toLowerCase().includes(query))
    if(!group.length)return ''
    const count=group.filter(s=>s.status==='responded').length
    return `<article><div class="heading"><h3>${kind}</h3><span class="soft">${checked?count+' of '+group.length+' responded':group.length+' sites'}</span></div>
      ${group.map(s=>{
        const lines=[s.code?'HTTP '+s.code:'',s.ms!=null?s.ms+' ms':''].filter(Boolean)
        return `<div class="stream-site">
          <div><strong>${esc(s.name)}</strong><p class="site-address">${esc(s.address)}</p></div>
          <div class="site-result">${statusPill(...(labels[s.status]||labels.untested))}<p>${esc(lines.join(' · '))}</p></div>
          <button data-stream="copy" aria-label="Copy address for ${esc(s.name)}">Copy</button>
        </div>`
      }).join('')}</article>`
  }).join('') || (sites.length?empty('No matching sites.'):'')
}

async function initStreaming(){
  const root=$('#streaming')
  const languages=root.querySelector('#stream-languages')
  const feedback=languages.querySelector('[role=status]')
  languages.onchange=()=>{feedback.textContent=''}
  languages.onsubmit=async event=>{
    event.preventDefault()
    event.stopPropagation()
    const button=languages.querySelector('button')
    button.disabled=true
    try{
      state.languages=await api('languages',Object.fromEntries(new FormData(languages)))
      feedback.textContent='Languages saved'
    }catch(error){feedback.textContent=error.message}
    finally{button.disabled=false}
  }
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
    if(run)report.textContent='Checking sites…'
    try{
      streamReport(root,await api(run?'stream_check':'stream_status',run?{}:undefined))
    }catch(e){
      streamReport(root,{vpn:false,sites:[]})
      root.querySelector('#stream-vpn').innerHTML=statusPill('VPN unverified','warning')
      report.textContent=e.message
    }finally{check.disabled=false}
  }
  add.onsubmit=async ev=>{
    ev.preventDefault()
    ev.stopPropagation()
    const submit=add.querySelector('button')
    if(submit.disabled)return
    const message=add.querySelector('[role=alert]')
    message.textContent=''
    submit.disabled=opener.disabled=add.querySelector('[data-stream=cancel]').disabled=true
    try{
      await api('stream_add',Object.fromEntries(new FormData(add)))
      opener.disabled=false
      adding(false)
      await update()
    }catch(e){
      if(add.hidden)notify(e.message)
      else message.textContent=e.message
    }finally{
      submit.disabled=opener.disabled=add.querySelector('[data-stream=cancel]').disabled=false
    }
  }
  root.onclick=async ev=>{
    const b=ev.target.closest('[data-stream]')
    if(!b||b.disabled)return
    const action=b.dataset.stream
    if(action==='sample')return openPlayer({id:'sample',kind:'Stream',title:'Playback test · MDN flower clip',episode:''},0)
    if(action==='check')return checkSites(true)
    if(action==='copy'){
      const address=b.closest('.stream-site').querySelector('.site-address')
      try{
        await navigator.clipboard.writeText(address.textContent)
        notify('Address copied')
      }catch{
        window.getSelection()?.selectAllChildren(address)
        notify('Address selected. Use your copy shortcut.')
      }
      return
    }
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
