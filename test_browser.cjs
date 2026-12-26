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
  for (const name of ['Home','Library','Discover','Queue','Services','Search']) {
    await tab(name)
    await page.waitForFunction(name=>document.querySelector('.active')?.textContent===name,name)
    assert(await page.evaluate(()=>document.body.scrollWidth<=innerWidth),name)
  }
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
  await page.fill('input[name=title]','Overlook')
  await page.click('#follow button')
  await page.click('[data-action=unfollow]')
  await page.waitForSelector('[data-action=unfollow]',{state:'detached'})
  assert.deepEqual(errors,[])
  await page.close()
  console.log('PASS',width)
}

async function run() {
  const temp = fs.mkdtempSync(path.join(os.tmpdir(),'reelbell-'))
  let server, browser
  try {
    for (const folder of ['movies','tv'])fs.mkdirSync(path.join(temp,folder))
    const clip = path.join(temp,'movies','Solstice (2024).mp4')
    execFileSync('ffmpeg',['-v','error','-f','lavfi','-i','testsrc2=s=320x180:r=24','-f','lavfi',
      '-i','sine=frequency=440','-t','8','-c:v','libx264','-threads','2','-c:a','aac','-movflags','+faststart',clip])
    execFileSync('ffmpeg',['-v','error','-i',clip,'-c','copy',path.join(temp,'tv','Overlook.S01E02.mkv')])
    server = spawn('python3',['-B','-c',`
from server import Server, Reelbell
app=Reelbell()
app.scan()
s=Server(('127.0.0.1',0),app)
print(s.server_port,flush=True)
s.serve_forever()
`],{cwd:__dirname,env:{PATH:process.env.PATH,MEDIA_ROOT:temp,DATA_DIR:path.join(temp,'state')},
      stdio:['ignore','pipe','inherit']})
    const port = Number((await once(server.stdout,'data'))[0])
    browser = await chromium.launch({args:['--disable-gpu','--disable-audio-output']})
    for(const width of [1440,320])await exercise(browser,'http://127.0.0.1:'+port,width)
  } finally {
    await browser?.close()
    if(server&&server.exitCode===null){server.kill();await once(server,'exit')}
    fs.rmSync(temp,{recursive:true,force:true})
  }
}
run().catch(e=>{console.error(e);process.exitCode=1})
