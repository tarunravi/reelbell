// Optional Chromium smoke test. Uses disposable media and a child with no service config.
const { chromium } = require('playwright')
const { spawn, execFileSync } = require('node:child_process')
const fs = require('node:fs')
const os = require('node:os')
const path = require('node:path')
const assert = require('node:assert/strict')
const { once } = require('node:events')

async function exercise(browser, url, width) {
  const page = await browser.newPage({viewport:{width,height:800}})
  const errors = []
  page.setDefaultTimeout(10000)
  page.on('pageerror',e=>errors.push(e.message))
  page.on('request',r=>{ if(!r.url().startsWith(url+'/'))errors.push('Nonlocal request') })
  await page.goto(url)
  await page.waitForSelector('.card')
  const tab = name => page.getByRole('link',{name,exact:true}).click()
  for (const name of ['Home','Library','Discover','Settings','Search']) {
    await tab(name)
    await page.waitForFunction(name=>document.querySelector('header [aria-current=page]')?.hash==='#'+name.toLowerCase(),name)
    assert(await page.evaluate(()=>document.body.scrollWidth<=innerWidth),name)
  }
  // Resolve an actual title request against the temporary library, with no sources.
  await page.fill('#find input','Solstice')
  await page.click('[data-action=by-title]')
  await page.selectOption('[name=kind]','movie')
  await page.fill('[name=year]','2024')
  await page.click('#title-request button')
  await page.getByRole('dialog').getByText('Already in your library.').waitFor()
  await page.click('dialog a[href="#queue"]')
  await page.locator('.request-row').getByText('Already in your library.').waitFor()
  assert.equal(await page.locator('.request-row').count(),1)
  await tab('Search')
  await page.fill('#find input','Sol')
  await page.click('.card')
  if(await page.locator('dialog [data-action=save]').textContent()==='+ My list')
    await page.click('dialog [data-action=save]')
  await page.getByText('✓ In my list',{exact:true}).waitFor()
  await page.click('dialog [data-action=play]')
  const playing = () => page.waitForFunction(()=>{
    const v=document.querySelector('video')
    return v && !v.paused && v.currentTime>.35 && v.readyState>=2
  })
  const cmd = name=>page.locator('[data-cmd='+name+']').first().click()
  const key = k=>page.keyboard.press(k)
  const fit = async()=>assert(await page.evaluate(()=>{
    const player=document.querySelector('#theater')
    const v=player.querySelector('video')
    const rect=v.getBoundingClientRect()
    return player.open && !v.controls && rect.width===innerWidth && rect.height===innerHeight &&
      player.scrollWidth<=innerWidth && player.scrollHeight<=innerHeight &&
      [...player.querySelectorAll('button,input')].every(el=>{
        const r=el.getBoundingClientRect()
        return !r.width || (r.left>=0 && r.right<=innerWidth)
      })
  }))
  const shot = async name=>{
    if(process.env.CUEHOUSE_SHOTS)await page.screenshot({animations:'disabled',path:path.join(process.env.CUEHOUSE_SHOTS,width+'-'+name+'.png')})
  }
  await playing()
  await fit()
  await page.waitForSelector('.screen.quiet')
  await page.mouse.move(120,112)
  await page.waitForSelector('.screen:not(.quiet)')
  await key('Space')
  await page.waitForSelector('.screen.paused')
  await shot('paused')
  await key('m')
  assert(await page.locator('video').evaluate(v=>v.muted))
  await cmd('mute')
  assert(await page.locator('video').evaluate(v=>!v.muted))
  if(width>700){
    await page.locator('#volume').click()
    assert(await page.locator('video').evaluate(v=>Math.abs(v.volume-.5)<.06))
  }
  await key('f')
  await page.waitForFunction(()=>document.fullscreenElement?.classList.contains('screen'))
  await fit()
  await cmd('full')
  await page.waitForFunction(()=>!document.fullscreenElement)
  await cmd('settings')
  await page.click('[data-rate="1.5"]')
  await cmd('fit')
  assert(await page.locator('video').evaluate(v=>v.playbackRate===1.5 && getComputedStyle(v).objectFit==='cover'))
  await fit()
  await shot('settings')
  await cmd('fit')
  await page.click('[data-rate="1"]')
  await key('Escape')
  assert(await page.isHidden('#options') && await page.isVisible('#theater'))
  const bar=await page.locator('#seek').boundingBox()
  await page.mouse.move(bar.x+bar.width*.5,bar.y+bar.height/2)
  await page.waitForSelector('.preview img')
  await shot('preview')
  await page.mouse.click(bar.x+bar.width*.5,bar.y+bar.height/2)
  await page.waitForFunction(()=>!document.querySelector('video').seeking && Math.abs(document.querySelector('video').currentTime-12)<.5)
  await key('j')
  await page.waitForFunction(()=>!document.querySelector('video').seeking && Math.abs(document.querySelector('video').currentTime-2)<.5)
  await key('l')
  await page.waitForFunction(()=>!document.querySelector('video').seeking && Math.abs(document.querySelector('video').currentTime-12)<.5)
  await key('k')
  await playing()
  await key('Escape')
  await page.waitForSelector('#theater',{state:'hidden'})
  await page.waitForFunction(async()=>{
    const d=await fetch('/api/home').then(r=>r.json())
    return Object.values(d.history).some(h=>h.position>11 && h.position<15 && !h.done)
  })
  assert.equal(await page.inputValue('#find input'),'Sol')
  await page.click('.card')
  await page.getByRole('button',{name:/Resume/}).click()
  await playing()
  assert(await page.locator('video').evaluate(v=>v.currentTime>11))
  await cmd('back')
  await tab('Library')
  await page.locator('.card').filter({hasText:'Overlook'}).first().click()
  await page.locator('#title-list [data-action=play]').first().click()
  await playing()
  await page.getByText('Season 1 · Episode 2').waitFor()
  await cmd('settings')
  await cmd('compat')
  await page.waitForFunction(()=>document.querySelector('video').src.includes('encode=1'))
  await playing()
  await key('k')
  await page.locator('#seek').click()
  await page.waitForFunction(()=>{
    const v=document.querySelector('video')
    return v.readyState>=2 && v.paused && Math.abs(Number(new URL(v.src).searchParams.get('start'))-12)<.6
  })
  await fit()
  await shot('episode')
  await key('k')
  await playing()
  await cmd('next')
  await page.getByText('Season 1 · Episode 3').waitFor()
  await playing()
  assert(await page.isHidden('[data-cmd=next]'))
  await key('k')
  await page.locator('#seek').press('End')
  await page.waitForFunction(()=>{
    const v=document.querySelector('video')
    return v.readyState>=2 && Number(new URL(v.src).searchParams.get('start'))>23
  })
  await key('k')
  await page.waitForSelector('.screen.ended')
  await page.getByRole('button',{name:'Replay',exact:true}).click()
  await playing()
  await key('Escape')
  await page.waitForSelector('#theater',{state:'hidden'})
  await page.locator('#title-return').click()
  await page.getByRole('button',{name:'My list',exact:true}).click()
  await page.locator('.card').filter({hasText:'Solstice'}).waitFor()
  assert.equal(await page.locator('.card').count(),1)
  await tab('Discover')
  await page.click('#follows summary')
  await page.fill('input[name=title]','Overlook')
  await page.click('#follow button')
  await page.click('[data-action=unfollow]')
  await page.waitForSelector('[data-action=unfollow]',{state:'detached'})
  assert.deepEqual(errors,[])
  await page.close()
  console.log('PASS',width)
}

// Exercise requests and source management without starting a client or contacting a feed.
async function requestFlows(browser,url,width){
  const page=await browser.newPage({viewport:{width,height:800}})
  const errors=[], submitted=[]
  const source={id:'source1',name:'Seaside <public>',kind:'rss',enabled:true}
  const home={token:'fixture',scanned:1,library:[],history:{},saved:{},managed:[],requests:[],recent:[],follows:{},sources:[source],feeds:{}}
  const offer={title:'Daylight.S01E04.1080p',id:'one',size:1e9,source:source.name,seeds:2,checkable:true}
  const handle=(name,data)=>{
    switch(name){
      case 'home':return home
      case 'requests':return home.requests
      case 'queue':return {state:'Connected',rows:[]}
      case 'screen': case 'stream_anime':return []
      case 'search':return [offer,{...offer,id:'two',checkable:false,source:'Back up',reason:'File size unavailable.'}]
      case 'request': {
        submitted.push(data)
        const r={title:data.title||offer.title,...data,id:'id'+submitted.length,state:'checking',message:'Inspecting release',updated:1}
        home.requests.unshift({...r,state:'review',message:'Two matches. Pick a release.'})
        return r
      }
      case 'retry_request':return Object.assign(home.requests.find(r=>r.id===data.id),{state:'waiting',message:'Looking for a match.'})
      case 'cancel_request':return Object.assign(home.requests.find(r=>r.id===data.id),{state:'cancelled',message:'Request cancelled.'})
      case 'source_edit':source.enabled=data.enabled;return source
      case 'source_remove':home.sources=home.sources.filter(s=>s.id!==data.id);return {ok:true}
      case 'source_test':return {count:4}
      case 'source_add':{
        const added={id:'second',name:data.name,kind:data.kind,enabled:true}
        home.sources.push(added)
        return added
      }
      default:errors.push('Unexpected call to '+name);return {}
    }
  }
  await page.route('**/api/**',async route=>{
    const req=route.request()
    const action=new URL(req.url()).pathname.slice(5)
    if(req.method()==='POST'&&req.headers()['x-cuehouse']!==home.token)errors.push('Missing token')
    if(action==='search'&&req.postDataJSON().query==='Timeout'){
      return route.fulfill({status:409,json:{error:'Source timed out. Retry from Sources.'}})
    }
    return route.fulfill({json:handle(action,req.method()==='POST'?req.postDataJSON():{})})
  })
  page.on('pageerror',e=>errors.push(e.message))
  page.on('request',r=>{if(!r.url().startsWith(url+'/'))errors.push('Nonlocal request')})
  page.setDefaultTimeout(8500)
  const tab=name=>page.getByRole('link',{name,exact:true}).click()
  const fit=async()=>assert(await page.evaluate(()=>document.body.scrollWidth<=innerWidth&&[...document.querySelectorAll('dialog[open]')].every(d=>d.scrollWidth<=d.clientWidth)))
  await page.goto(url+'/#search')
  await page.fill('#find input','Timeout')
  await page.click('#find button')
  await page.getByText('Source timed out. Retry from Sources.').waitFor()
  await page.fill('#find input','Daylight')
  await page.click('#find button')
  await page.click('.raw-releases > summary')
  await page.click('.variants > summary')
  await page.getByText('File size unavailable.').waitFor()
  await fit()
  await page.click('[data-action=request]')
  await page.getByText('Two matches. Pick a release.').waitFor()
  assert.deepEqual(submitted,[{offerId:'one'}])
  assert.equal(await page.inputValue('#find input'),'Daylight')
  await page.click('[data-action=by-title]')
  await page.selectOption('[name=kind]','series')
  assert(await page.isVisible('#series-info'))
  assert(!await page.isVisible('[name=episode]'))
  await page.selectOption('[name=kind]','episode')
  await page.fill('[name=episode]','7')
  await page.selectOption('[name=quality]','1080p')
  await fit()
  await page.click('#title-request button')
  await page.locator('dialog .result').waitFor()
  assert.deepEqual(submitted[1],{title:'Daylight',kind:'episode',season:1,episode:7,quality:'1080p'})
  await page.click('dialog a[href="#queue"]')
  await page.locator('[data-action=retry-request]').first().click()
  await page.getByText('Looking for a match.').waitFor()
  await page.locator('[data-action=cancel-request]').first().click()
  await page.getByText('Request cancelled.').waitFor()
  await fit()
  await page.locator('.settings-nav a[href="#sources"]').click()
  await page.click('[data-action=source-test]')
  await page.getByText('Connected · 4 releases').waitFor()
  await page.click('[data-action=toggle-source]')
  await page.getByText('Paused',{exact:true}).waitFor()
  await page.click('[data-action=new-source]')
  await page.fill('[name=name]','My released videos')
  await page.fill('[name=url]','https://videos.invalid/feed')
  await page.fill('[name=apiKey]','test-key')
  await fit()
  await page.click('#source-add button')
  await page.getByText('My released videos').waitFor()
  assert(!await page.locator('body').innerText().then(s=>s.includes('test-key')))
  await page.locator('[data-action=remove-source]').first().click()
  await page.click('[data-action=confirm-remove]')
  await page.getByText(source.name,{exact:true}).waitFor({state:'detached'})
  await fit()
  assert.deepEqual(errors,[])
  await page.close()
  console.log('PASS request and source actions',width)
}

// Exercise actual touch events in landscape and a failed stream without a private library.
async function touchPlayer(browser,url){
  const page=await browser.newPage({viewport:{width:812,height:375},hasTouch:true,isMobile:true})
  page.setDefaultTimeout(7500)
  const errors=[]
  page.on('pageerror',e=>errors.push(e.message))
  page.on('request',r=>{if(!r.url().startsWith(url+'/'))errors.push('Nonlocal request')})
  await page.goto(url+'/#library')
  await page.locator('.card').filter({hasText:'Solstice'}).tap()
  await page.route('**/play/*',route=>route.fulfill({status:503,body:''}))
  await page.locator('dialog [data-action=play]').tap()
  await page.waitForSelector('.player-error')
  await page.tap('[data-cmd=fallback]')
  await page.waitForSelector('.screen.quiet')
  await page.touchscreen.tap(400,176)
  await page.waitForSelector('.screen:not(.quiet)')
  assert(await page.locator('video').evaluate(v=>!v.paused && v.src.includes('encode=1')))
  await page.tap('.transport [data-cmd=toggle]')
  await page.waitForSelector('.screen.paused')
  await page.tap('[data-cmd=rewind]')
  await page.waitForFunction(()=>{
    const v=document.querySelector('video')
    return v.readyState>=2 && v.paused && Number(new URL(v.src).searchParams.get('start'))<10
  })
  await page.tap('[data-cmd=settings]')
  await page.tap('[data-rate="1.25"]')
  await page.tap('[data-cmd=settings]')
  if(process.env.CUEHOUSE_SHOTS)await page.screenshot({path:path.join(process.env.CUEHOUSE_SHOTS,'landscape.png')})
  await page.tap('.transport [data-cmd=toggle]')
  await page.waitForFunction(()=>document.querySelector('video').currentTime>.2)
  await page.tap('[data-cmd=back]')
  await page.waitForFunction(()=>!document.querySelector('#theater').open && !document.querySelector('video').src)
  assert.deepEqual(errors,[])
  await page.close()
  console.log('PASS touch, recovery and landscape')
}

async function expiredSession(browser,url){
  const page=await browser.newPage({viewport:{width:320,height:568},hasTouch:true,isMobile:true})
  page.setDefaultTimeout(5000)
  // Browser request events can include the planned location of a manual redirect.
  // Check what actually arrived at the fixture server.
  await page.goto(url+'/#library')
  await page.waitForFunction(()=>items.length)
  await page.evaluate(()=>api('session-fixture',{}).catch(()=>{}))
  const dialog=page.getByRole('dialog',{name:'Sign in again'})
  await dialog.waitFor()
  assert(await dialog.evaluate(el=>el.scrollWidth<=el.clientWidth))
  await Promise.all([page.waitForEvent('load'),dialog.getByText('Sign in',{exact:true}).tap()])
  await page.waitForFunction(()=>items.length)
  const counts=await (await page.request.get(url+'/session-counts')).json()
  assert.deepEqual(counts,{posts:1,followed:0})
  assert.equal(await dialog.count(),0)
  assert(page.url().endsWith('#library'))
  await page.close()
  console.log('PASS expired login handled without replaying the action')
}

async function run() {
  const temp = fs.mkdtempSync(path.join(os.tmpdir(),'cuehouse-'))
  let server, browser
  try {
    for (const folder of ['movies','tv'])fs.mkdirSync(path.join(temp,folder))
    const clip = path.join(temp,'movies','Solstice (2024).mp4')
    execFileSync('ffmpeg',['-v','error','-f','lavfi','-i','testsrc2=s=320x180:r=24','-f','lavfi',
      '-i','sine=frequency=440','-t','24','-c:v','libx264','-threads','2','-c:a','aac','-movflags','+faststart',clip])
    execFileSync('ffmpeg',['-v','error','-i',clip,'-c','copy',path.join(temp,'tv','Overlook.S01E02.mkv')])
    fs.copyFileSync(path.join(temp,'tv','Overlook.S01E02.mkv'),path.join(temp,'tv','Overlook.S01E03.mkv'))
    server = spawn('python3',['-B','-c',`
from server import Server, Handler, Cuehouse, byte_range, stream_client
# A real HTTP redirect is needed for WebKit and Chromium to exercise the same fetch path.
post,get=Handler.do_POST,Handler.do_GET
counts=dict(posts=0,followed=0)
def login_count(handler):
    if handler.path == "/session-counts":
        return handler.send(counts)
    if handler.path == "/login-fixture":
        counts['followed'] += 1
    return get(handler)
Handler.do_GET=login_count
def login_fixture(handler):
    if handler.path != "/api/session-fixture":
        return post(handler)
    counts['posts'] += 1
    handler.rfile.read(int(handler.headers["Content-Length"]))
    handler.send_response(302)
    handler.send_header("Location", "/login-fixture")
    handler.end_headers()
Handler.do_POST = login_fixture
from contextlib import contextmanager
from io import BytesIO
app=Cuehouse()
app.run()
# Browser downloads bypass route interception. Serve the disposable video through
# the actual /watch handler and replace just the VPN socket with a byte fixture.
fixture = next(r["path"].read_bytes() for r in app.library.values() if r["kind"] == "Movie")
resolve, channel = app.streams.resolve, stream_client.channel
app.streams.resolve = lambda ident: "https://fixture.invalid/clip.mp4" if ident == "b"*32 else resolve(ident)
@contextmanager
def fixture_channel(op, **params):
    if op == "video" and params.get("url") == "https://fixture.invalid/clip.mp4":
        size = len(fixture)
        a,b = byte_range(params.get("span") or "bytes=0-",size)
        yield dict(size=b-a+1, span=f"bytes {a}-{b}/{size}"), BytesIO(fixture[a:b+1])
    else:
        with channel(op, **params) as response:
            yield response
stream_client.channel = fixture_channel
s=Server(('127.0.0.1',0),app)
print(s.server_port,flush=True)
s.serve_forever()
`],{cwd:__dirname,env:{PATH:process.env.PATH,MEDIA_ROOT:temp,DATA_DIR:path.join(temp,'state')},
      stdio:['ignore','pipe','inherit']})
    const port = Number((await once(server.stdout,'data'))[0])
    browser = await chromium.launch({args:['--disable-gpu','--disable-audio-output']})
    await require('./test_fragments.cjs')(browser,'http://127.0.0.1:'+port)
    await require('./test_shelves.cjs')(browser,'http://127.0.0.1:'+port)
    await require('./test_inline.cjs')(browser,'http://127.0.0.1:'+port)
    await require('./test_mobile_watch.cjs')(browser,'http://127.0.0.1:'+port)
    await expiredSession(browser,'http://127.0.0.1:'+port)
    await require('./test_player_options.cjs')(browser,'http://127.0.0.1:'+port)
    await require('./test_browse.cjs')(browser,'http://127.0.0.1:'+port)
    await require('./test_search.cjs')(browser,'http://127.0.0.1:'+port)
    for(const width of [1440,320]){
      await requestFlows(browser,'http://127.0.0.1:'+port,width)
      await exercise(browser,'http://127.0.0.1:'+port,width)
    }
    await touchPlayer(browser,'http://127.0.0.1:'+port)
    const local='http://cuehouse.localhost:'+port
    const page=await browser.newPage()
    await page.goto(local+'/#streaming')
    const prefs=page.locator('#stream-languages')
    assert.equal(await prefs.locator('[name=sub]').inputValue(),'en')
    assert.equal(await prefs.locator('[name=dub]').inputValue(),'en')
    await prefs.locator('[name=sub]').selectOption('es')
    await prefs.locator('[name=dub]').selectOption('off')
    await prefs.locator('button').click()
    await prefs.getByText('Languages saved').waitFor()
    await page.reload()
    await prefs.waitFor()
    assert.equal(await prefs.locator('[name=sub]').inputValue(),'es')
    assert.equal(await prefs.locator('[name=dub]').inputValue(),'off')
    await page.getByText('VPN unavailable',{exact:true}).waitFor()
    assert(await page.evaluate(async()=>{
      const result=await api('stream_check',{})
      return result.vpn===false && Array.isArray(result.sites) && result.sites.length===0
    }))
    await page.close()
    console.log('PASS local hostname and closed VPN')
    await require('./test_streaming.cjs')(browser,'http://127.0.0.1:'+port)
  } finally {
    await browser?.close()
    if(server&&server.exitCode===null){server.kill();await once(server,'exit')}
    fs.rmSync(temp,{recursive:true,force:true})
  }
}
run().catch(e=>{console.error(e);process.exitCode=1})
