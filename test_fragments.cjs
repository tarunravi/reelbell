// Exercise the WebKit MediaSource path on a disposable Matroska file.
const assert=require('node:assert/strict')

module.exports=async function fragments(browser,origin){
  const page=await browser.newPage()
  page.setDefaultTimeout(12000)
  const errors=[],starts=[]
  page.on('pageerror',e=>errors.push(e.message))
  page.on('request',request=>{
    const url=new URL(request.url())
    if(url.pathname.startsWith('/stream/'))starts.push(Number(url.searchParams.get('start')))
  })
  await page.addInitScript(()=>Object.defineProperty(navigator,'vendor',{get:()=>'Apple Computer, Inc.'}))
  await page.route('**/api/progress',r=>r.fulfill({json:{ok:true}}))
  await page.goto(origin+'/#library')
  await page.locator('.card').filter({hasText:'Overlook'}).first().click()
  await page.locator('dialog .line [data-action=play]').first().click()
  const playing=()=>page.waitForFunction(()=>{
    const v=document.querySelector('video')
    return v.currentSrc.startsWith('blob:') && !v.paused && v.currentTime>.35
  })
  await playing()
  const initial=await page.locator('video').getAttribute('src')
  await page.keyboard.press('l')
  await page.waitForFunction(first=>document.querySelector('video').src!==first,initial)
  await playing()
  assert(starts[0]===0 && starts[1]>10)
  await page.keyboard.press('Escape')
  await page.waitForFunction(()=>!document.querySelector('video').src)
  assert.deepEqual(errors,[])
  await page.close()
  console.log('PASS fragmented MP4 buffer, seek and cleanup')
}
