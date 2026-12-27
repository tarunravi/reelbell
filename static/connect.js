'use strict'

function settingsIcon(key){
  const paths={
    settings:'M3 3h7v7H3z M14 3h7v7h-7z M3 14h7v7H3z M14 14h7v7h-7z',
    connections:'M9 5V2m6 3V2M5 6h14M7 6v5a5 5 0 0 0 10 0V6m-5 10v3a2 2 0 0 0 2 2h4',
    queue:'M3 5h18M3 11h9M3 17h5M17 10v11m-4-4 4 4 4-4',
    sources:'M3 6l9-4 9 4-9 4z M3 11l9 4 9-4M3 16l9 4 9-4',
    streaming:'M4 4h16q2 0 2 2v10q0 2-2 2H4q-2 0-2-2V6q0-2 2-2ZM10 8l5 3-5 3ZM8 21h8'
  }
  return `<svg class="pref-icon" aria-hidden="true" viewBox="0 0 24 24"><path d="${paths[key]}"/></svg>`
}

function connections(){
  return `<section id="connections">
    <div class="cn-row"><h1>Connections</h1><button data-check>Refresh status</button></div>
    <ol>
      <li><h2>Cuehouse server</h2><strong>${esc(location.origin)}</strong>
        <p>This address serves your library and relays online video through the playback VPN.</p><p data-server role="status">Checking server and playback VPN…</p></li>
      <li><h2>qBittorrent</h2>
        <div class="cn-row"><strong data-endpoint>Checking Web UI address…</strong>
          <button data-test disabled>Test connection</button></div>
        <p data-result role="status"></p>
        <details><summary>Set or change the port</summary>
          <p>In qBittorrent, find the port under Settings → Web UI. On the Cuehouse server,
          use the generated setting below for a client on the same machine. Keep credentials in
          <code>QBIT_USERNAME_FILE</code> and <code>QBIT_PASSWORD_FILE</code>.</p>
          <div class="cn-row"><label>Web UI port <input data-port type="number" value="8080" min="1" max="65535" required></label>
          <code data-setting></code></div>
          <p>Wait for transfers and requests to finish. Restart Cuehouse, refresh this page and test the connection.</p>
        </details></li>
      <li><h2>Feeds and indexes</h2>
        <div class="cn-row"><p data-feeds>Checking download feeds…</p><a href="#sources">Manage feeds →</a></div>
        <div class="cn-row"><p data-indexes>Checking stream indexes…</p><a href="#streaming">Manage indexes →</a></div><p>Each index can return multiple streams. Archive search and saved video feeds are checked separately.</p>
      </li>
      <li><h2>Roku <span>Optional</span></h2><div data-tv role="status">Checking pairing…</div></li>
    </ol>
  </section>`
}

async function initConnections(){
  const root=document.querySelector('#connections')
  if(!root || root.dataset.ready)return
  root.dataset.ready='true'
  const find=key=>root.querySelector('[data-'+key+']')
  const check=find('check'), test=find('test'), tv=find('tv')
  function report(key,value,tone=''){
    const node=find(key)
    node.textContent=value
    node.dataset.tone=tone
  }
  const port=find('port')
  function setting(){
    const valid=port.checkValidity()
    find('setting').textContent=valid?'QBIT_URL=http://127.0.0.1:'+port.valueAsNumber:'Use a port from 1 to 65535.'
  }
  port.oninput=setting
  setting()
  async function refresh(){
    check.disabled=test.disabled=true
    report('server','Checking server and playback VPN…')
    report('result','')
    try{
      const {endpoint,vpn,feeds,indexes}=await api('connection_status',{})
      if(vpn)report('server','Server connected · Playback VPN ready','ok')
      else report('server','Playback VPN unavailable. Check the VPN reader and its socket on the server.','issue')
      report('endpoint',endpoint || (endpoint===null?'Invalid Web UI address':'No download client connected'))
      if(endpoint){
        const address=new URL(endpoint)
        port.value=address.port || (address.protocol==='https:'?443:80)
        setting()
      }
      test.disabled=!endpoint
      if(endpoint)report('result','Check the Web UI port and version without starting a transfer.')
      else if(!endpoint && endpoint!==null && location.port==='19672')report('result','Local preview · Downloads are intentionally disconnected. This page cannot test the live client.')
      else report('result','Streaming works independently. To enable server downloads, configure QBIT_URL and restart Cuehouse.','issue')
      const errors=n=>n?' · '+n+' with errors':''
      report('feeds',`Download feeds · ${feeds.enabled} of ${feeds.total} enabled`+errors(feeds.errors),
        feeds.errors?'issue':feeds.enabled?'ok':'')
      report('indexes',`Stream indexes · ${indexes.total} configured`+errors(indexes.errors),
        indexes.errors?'issue':indexes.total?'ok':'')
    }catch{
      report('server','Check the private server or reload the page, then retry.','issue')
      for(const key of ['endpoint','feeds','indexes'])report(key,'Status unavailable')
    }finally{check.disabled=false}
  }
  check.onclick=refresh
  test.onclick=async()=>{
    check.disabled=test.disabled=true
    report('result','Checking qBittorrent…')
    try{
      const {endpoint,version}=await api('connection_test',{})
      report('endpoint',endpoint)
      report('result','Connected · qBittorrent '+version+' · '+new Date().toLocaleTimeString(),'ok')
    }catch(error){report('result','Test failed. '+error.message,'issue')}
    finally{check.disabled=test.disabled=false}
  }

  let timer
  async function pair(route='tv_status', message=''){
    clearInterval(timer)
    tv.textContent='Checking pairing…'
    try{
      const info=await api(route,{})
      if(!root.isConnected)return
      if(route==='tv_revoke')return pair('tv_status')
      if(route==='tv_code'){
        tv.innerHTML=`<p>Enter this address and one-time code in Cuehouse on your Roku.</p>
          <strong>${esc(info.url)}</strong><div class="cn-row">
          <strong class="cn-code">${esc(info.code)}</strong><p aria-live="off" data-expiry></p></div>
          <button data-renew>Get new code</button>`
        find('renew').onclick=()=>pair('tv_code')
        let polling=false
        const tick=async()=>{
          if(!root.isConnected){clearInterval(timer);return}
          const left=Math.ceil(info.expires-Date.now()/1000)
          if(!(left>0))return pair('tv_status','Code expired.')
          const expiry=find('expiry')
          expiry.textContent='Expires in '+Math.floor(left/60)+':'+String(left%60).padStart(2,'0')
          if(left%4 || polling)return
          polling=true
          try{
            const status=await api('tv_status',{})
            if(expiry.isConnected && status.paired)pair()
          }catch{ /* Keep the countdown running during a temporary outage. */ }
          finally{polling=false}
        }
        timer=setInterval(tick,1000)
        tick()
        return
      }
      if(!info.enabled){
        tv.innerHTML='<p>TV pairing is off. Set <code>CUEHOUSE_TV_HOST</code> to the server’s private IPv4 address and restart Cuehouse. Keep port 19250 on your trusted home network.</p>'
        return
      }
      const status=info.paired?'Paired with '+esc(info.name||'TV'):
        esc(message)+' Open Cuehouse on your Roku. Use a trusted home network only. This connection is unencrypted.'
      tv.innerHTML=`<p data-tone="${info.paired?'ok':''}">${status}</p>
        <div class="cn-row"><strong>${esc(info.url)}</strong>
        <button data-pair>${info.paired?'Disconnect TV':'Get pairing code'}</button></div>`
      find('pair').onclick=()=>{
        if(!info.paired)return pair('tv_code')
        if(confirm('Disconnect this TV from Cuehouse?'))pair('tv_revoke')
      }
    }catch{
      tv.innerHTML='<p data-tone="issue">Couldn’t check TV pairing. Check the server and try again.</p><button data-retry>Retry pairing status</button>'
      find('retry').onclick=()=>pair()
    }
  }
  await Promise.all([refresh(),pair()])
}
