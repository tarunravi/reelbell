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
  for (const name of ['Home','Library','Discover','Queue','Sources','Search']) {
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
  const playing = () => page.waitForFunction(()=>document.querySelector('video')?.currentTime>.4)
  await playing()
  await Promise.all([page.waitForResponse(r=>r.url().endsWith('/api/progress')&&r.ok()),
    page.keyboard.press('Escape')])
  await tab('Library')
  await page.locator('.card').filter({hasText:'Overlook'}).click()
  await page.locator('dialog [data-action=play]').first().click()
  await playing()
  await page.click('[data-action=encode]')
  await playing()
  await page.keyboard.press('Escape')
  await page.waitForFunction(async()=>{
    const d=await fetch('/api/home').then(r=>r.json())
    return Object.values(d.history).filter(h=>h.position>0).length===2
  })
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
  await page.click('summary')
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
  await tab('Sources')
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

async function run() {
  const temp = fs.mkdtempSync(path.join(os.tmpdir(),'cuehouse-'))
  let server, browser
  try {
    for (const folder of ['movies','tv'])fs.mkdirSync(path.join(temp,folder))
    const clip = path.join(temp,'movies','Solstice (2024).mp4')
    execFileSync('ffmpeg',['-v','error','-f','lavfi','-i','testsrc2=s=320x180:r=24','-f','lavfi',
      '-i','sine=frequency=440','-t','8','-c:v','libx264','-threads','2','-c:a','aac','-movflags','+faststart',clip])
    execFileSync('ffmpeg',['-v','error','-i',clip,'-c','copy',path.join(temp,'tv','Overlook.S01E02.mkv')])
    server = spawn('python3',['-B','-c',`
from server import Server, Cuehouse
app=Cuehouse()
app.run()
s=Server(('127.0.0.1',0),app)
print(s.server_port,flush=True)
s.serve_forever()
`],{cwd:__dirname,env:{PATH:process.env.PATH,MEDIA_ROOT:temp,DATA_DIR:path.join(temp,'state')},
      stdio:['ignore','pipe','inherit']})
    const port = Number((await once(server.stdout,'data'))[0])
    browser = await chromium.launch({args:['--disable-gpu','--disable-audio-output']})
    for(const width of [1440,320]){
      await requestFlows(browser,'http://127.0.0.1:'+port,width)
      await exercise(browser,'http://127.0.0.1:'+port,width)
    }
  } finally {
    await browser?.close()
    if(server&&server.exitCode===null){server.kill();await once(server,'exit')}
    fs.rmSync(temp,{recursive:true,force:true})
  }
}
run().catch(e=>{console.error(e);process.exitCode=1})
