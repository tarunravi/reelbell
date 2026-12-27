'use strict'

function queueIcon(name){
  const icons={
    reel:'M5 5h14v14H5z M9 5v14m6-14v14M5 10h4m6 0h4M5 14h4m6 0h4M9 12h6',
    download:'M12 3v12m-5-5 5 5 5-5M4 16v4h16v-4',
    check:'M4 12l5 5L20 6',
    alert:'M12 8v5m0 3v.1M12 3 2 20h20Z',
    tray:'M4 9l3-5h10l3 5 1 10H3L4 9Zm0 2h5l1 3h4l1-3h5',
    clock:'M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0M12 7v5l3 2'
  }
  return `<svg viewBox="0 0 24 24" aria-hidden="true"><path d="${icons[name]}"/></svg>`
}

function queueArt(r){
  const clean=s=>String(s).toLowerCase().replace(/[^\p{L}\p{N}]+/gu,' ').trim()
  const title=clean(r.title)
  const match=title && items.find(e=>{
    if(!/^[a-f0-9]{32}$/.test(e.id)||clean(e.title)!==title)return false
    if(r.year && e.year && Number(r.year)!==Number(e.year))return false
    if(r.kind==='movie')return e.kind==='Movie'
    if(r.kind==='episode'){
      const ep=/^S(\d+)E(\d+)$/i.exec(e.episode)
      return ep && Number(ep[1])===r.season && Number(ep[2])===r.episode
    }
    return r.kind!=='series'||e.kind==='Series'
  })
  const initials=String(r.title).match(/[\p{L}\p{N}]+/gu)?.slice(0,2).map(s=>Array.from(s)[0]).join('')
  return `<div class="queue-art" aria-hidden="true">${queueIcon('reel')}
    <b>${esc(initials?.toUpperCase())}</b>${match?image(match):''}</div>`
}

function queueTime(seconds){
  return seconds?new Date(seconds*1000).toLocaleString(undefined,{
    month:'short',day:'numeric',hour:'numeric',minute:'2-digit'
  }):'Never'
}

function requestLine(r){
  const [label,tone]=requestState(r)
  const canChange=['waiting','review','failed'].includes(r.state)
  const spec=[{movie:'Movie',episode:'Episode',series:'Series'}[r.kind],r.year,
    r.kind==='series'?'From season '+(r.season??1):r.kind==='episode'?'S'+r.season+' E'+r.episode:null,
    r.quality!=='any'?r.quality:null].filter(Boolean).join(' · ')
  return `<article class="request-row" data-request-id="${esc(r.id)}" data-state="${esc(r.state)}">
    ${queueArt(r)}
    <div class="queue-body">
      <div class="byline">${statusPill(label,tone)}<span class="soft">${esc(queueTime(r.updated))}</span></div>
      <h3>${esc(r.title)}</h3>
      ${spec?`<p>${esc(spec)}</p>`:''}
      <p class="reason ${tone}">${esc(r.message)}</p>
      ${r.attempts?.length?`<details><summary>${r.attempts.length} skipped releases</summary>${r.attempts.map(a=>`<p>${esc(a.source)} · ${esc(a.title)}<br>${esc(a.reason)}</p>`).join('')}</details>`:''}
      ${r.nextCheck?`<p>Next check ${esc(queueTime(r.nextCheck))}</p>`:''}
      ${r.release&&r.release!==r.title?`<details><summary>Selected release</summary><p>${esc(r.release)}</p></details>`:''}
      ${canChange?`<div class="actions">${button('Retry','retry-request',r.id)}${button('Cancel request','cancel-request',r.id,'plain')}</div>`:''}
    </div>
  </article>`
}

function queue(){
  const requests=state.requests, managed=state.managed
  const history=managed.map(j=>{
    const icon=j.state==='Ready'?'check':j.state==='Transferring'?'download':'alert'
    return `<div class="queue-record">${queueIcon(icon)}<div><strong>${esc(j.title)}</strong>
      <p>${esc(j.state)} · ${esc(bytes(j.size))}</p></div></div>`
  }).join('')
  return `<section class="queue-view">
    <div class="heading"><h1>Queue</h1>
      <div class="actions"><a href="#search" class="button primary">New request</a>${button('Refresh','refresh')}</div>
    </div>
    <div class="queue-columns">
      <div class="queue-requests"><h2>Requests <span>${requests.length}</span></h2>
        ${requests.map(requestLine).join('')||`<div class="queue-blank">${queueIcon('tray')}<h3>No requests yet</h3><p>Search for a movie or series to add it here.</p></div>`}
      </div>
      <aside class="queue-transfers">
        <h2>Transfers</h2>
        <div id="client" aria-live="polite">Checking qBittorrent…</div>
        ${history?`<details class="queue-history"><summary>Managed transfers · ${managed.length}</summary>${history}</details>`:''}
      </aside>
    </div>
  </section>`
}

function queueTransfer(j){
  const progress=Math.min(1,Math.max(0,Number(j.progress)||0))
  const complete=progress===1
  const failed=/error|missing/i.test(j.state)
  const waiting=/stall|stop|paus|queued/i.test(j.state)
  const icon=failed?'alert':complete?'check':waiting?'clock':'download'
  const labels={stalledDL:'Waiting for peers',stoppedDL:'Stopped',queuedDL:'Queued',downloading:'Downloading',
    metaDL:'Getting metadata',uploading:'Seeding',checkingDL:'Checking files',stalledUP:'Seeding',stoppedUP:'Stopped'}
  const request=state.requests.find(r=>r.id===j.request)
  const status=complete&&request?.state==='transferring'?'Verifying file':
    Object.hasOwn(labels,j.state)?labels[j.state]:j.state
  const speed=j.speed>0?bytes(j.speed)+'/s':''
  const percent=complete?'100%':Math.floor(progress*100)+'%'
  return `<article class="queue-transfer" data-phase="${icon}">
    <div class="queue-phase">${queueIcon(icon)}${esc(status)}<span>${esc(percent)}</span></div>
    <h3>${esc(j.title)}</h3>
    <progress aria-label="${esc(j.title)}" max="1" value="${progress}"></progress>
    <p>${esc(bytes(j.size))}<span>${esc(speed)}</span></p>
  </article>`
}

async function client(){
  const box=$('#client')
  if(!box)return
  try{
    const q=await api('queue')
    if(!box.isConnected)return
    const count=q.rows.length
    const status=statusPill(q.state,q.state==='Connected'?'positive':'warning')
    if(page()==='sources'){
      box.innerHTML=`${status} ${count} ${count===1?'job':'jobs'}`
      return
    }
    box.innerHTML=`<div class="queue-connection"><strong>qBittorrent</strong>${status}</div>`+
      (q.rows.map(queueTransfer).join('')||`<div class="queue-record">${queueIcon('download')}<p>${q.state==='Connected'?'No active transfers.':'Connect qBittorrent to see transfers.'}</p></div>`)
  }catch(e){box.textContent='qBittorrent unavailable. '+e.message}
}
