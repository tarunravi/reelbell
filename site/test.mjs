// Run with Node and Playwright after building the Roku developer zip.
import {execFileSync} from 'node:child_process'
import {createRequire} from 'node:module'
import {fileURLToPath} from 'node:url'
import assert from 'node:assert/strict'
const {chromium}=createRequire(import.meta.url)('playwright')
const source=execFileSync('python3',['-B',fileURLToPath(new URL('./build.py',import.meta.url))],{maxBuffer:3000000})
const worker=(await import('data:text/javascript;base64,'+source.toString('base64'))).default
const origin='https://cuehouse.test'
for(const path of ['/api/home','/tv/home','/connections.py','/index.html','/static/','/app.js']){
  assert.equal((await worker.fetch(new Request(origin+path))).status,404)
}
const pkg=await worker.fetch(new Request(origin+'/cuehouse-roku.zip'))
assert.equal(pkg.headers.get('content-type'),'application/zip')
assert.equal(Buffer.from(await pkg.arrayBuffer()).subarray(0,2).toString(),'PK')
const browser=await chromium.launch()
try{
  for(const width of [1440,820,390,320]){
    const page=await browser.newPage({viewport:{width,height:width>900?850:820}})
    const errors=[]
    page.on('pageerror',e=>errors.push(e.message))
    page.setDefaultTimeout(5000)
    await page.route('**/*',async route=>{
      const url=route.request().url()
      if(new URL(url).origin!==origin){errors.push('External request');return route.abort()}
      const response=await worker.fetch(new Request(url))
      return route.fulfill({status:response.status,headers:Object.fromEntries(response.headers),body:Buffer.from(await response.arrayBuffer())})
    })
    await page.goto(origin)
    await page.evaluate(()=>document.fonts.ready)
    for(const id of ['web','mac','tv']){
      await page.click('[aria-controls='+id+']')
      await page.waitForSelector('#'+id+':visible')
      assert(await page.evaluate(()=>document.body.scrollWidth<=innerWidth && [...document.images].every(i=>i.naturalWidth>0)))
      if(process.env.CUEHOUSE_SHOTS && (width===1440||width===390))
        await page.screenshot({animations:'disabled',fullPage:true,path:process.env.CUEHOUSE_SHOTS+'/public-'+id+'-'+width+'.png'})
    }
    await page.keyboard.press('ArrowRight')
    await page.waitForSelector('#web:visible')
    await page.click('.setup')
    await page.fill('#origin','https://example.org')
    await page.click('dialog .cta')
    assert(await page.evaluate(()=>!document.querySelector('input').validity.valid))
    await page.keyboard.press('Escape')
    assert.deepEqual(errors,[])
    await page.close()
    console.log('PASS landing and installer',width)
  }
}finally{await browser.close()}
