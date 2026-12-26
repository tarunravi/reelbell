// Test the in-player menus with disposable video and subtitle fixtures.
const assert=require('node:assert/strict')

module.exports=async function playerOptions(browser,url){
  const page=await browser.newPage({viewport:{width:1280,height:840}})
  page.setDefaultTimeout(6000)
  const errors=[]
  page.on('pageerror',e=>errors.push(e.message))
  const original='/watch/'+'b'.repeat(32),alternate='/watch/'+'c'.repeat(32)
  const captions='/subtitle/'+'d'.repeat(32)+'.vtt'
  await page.route('**/*',route=>{
    const request=route.request().url()
    if(!request.startsWith(url+'/')){
      errors.push('Nonlocal request')
      return route.abort()
    }
    if(request===url+'/api/progress')return route.fulfill({json:{ok:true}})
    // Both source IDs serve the generated MP4. Only their advertised resolutions differ.
    if(request===url+alternate)return route.continue({url:url+original})
    if(request===url+captions)return route.fulfill({contentType:'text/vtt',
      body:'WEBVTT\n\n00:00:00.100 --> 00:00:21.500\nEnglish fixture\n'})
    return route.continue()
  })
  const showing=text=>page.waitForFunction(text=>{
    const video=document.querySelector('#watch-stage video')
    const active=Array.from(video.textTracks).filter(t=>t.mode==='showing')
    return active.length===1 && active[0].activeCues?.[0]?.text===text
  },text)
  const menu=cmd=>page.click('#watch-stage [data-cmd='+cmd+']')
  const choose=selector=>page.click('#options '+selector)
  try{
    await page.goto(url+'/#library')
    await page.waitForFunction(()=>items.some(e=>e.kind==='Movie'))
    await page.evaluate(captions=>{
      main.innerHTML='<div id="watch-stage" style="max-width:860px"></div>'
      const row=(id,quality)=>{
        const entry={id:id.repeat(32),title:'Solstice',kind:'Stream',language:'Sub · PT',quality}
        return {entry,quality,language:entry.language}
      }
      const first=row('b','360p'),second=row('c','480p')
      window.swaps=[]
      const preferred={
        playback:{quality:0,captionMode:'auto'},session:{},source:first,
        alternatives:()=>[first,second],
        onSource:(source,at,paused)=>{
          swaps.push({quality:source.quality,at,paused})
          return openPlayer(source.entry,at,{...preferred,source,paused})
        },
        subtitles:()=>Promise.resolve([{language:'en',label:'English',url:captions,end:21.5}])
      }
      return openPlayer(first.entry,3,preferred)
    },captions)
    await page.waitForFunction(()=>playerPosition()>3.05 && !document.querySelector('#watch-stage video').paused)
    await page.click('.transport [data-cmd=toggle]')
    await page.waitForFunction(()=>document.querySelector('#watch-stage video').paused)
    const pausedAt=await page.evaluate(()=>playerPosition())
    await showing('English fixture')
    assert.equal(await page.evaluate(()=>document.querySelector('video track').track.cues[0].line),1)
    assert.equal(await page.evaluate(()=>preferredTiming([{end:27},{end:22}],24)),1)
    await menu('languages')
    assert.equal(await page.locator('#options [data-extra="0"][aria-pressed=true]').innerText(),'English')
    await choose('[data-subtitle="off"]')
    await page.waitForFunction(()=>!Array.from(document.querySelector('video').textTracks).some(t=>t.mode==='showing'))
    await menu('settings')
    await choose('[data-quality="480"]')
    await page.waitForFunction(path=>{
      const video=document.querySelector('#watch-stage video')
      return video.currentSrc===path && video.readyState>=2 && !video.seeking
    },url+alternate)
    const [swap]=await page.evaluate(()=>swaps)
    assert.equal(swap.quality,'480p')
    assert.equal(swap.paused,true)
    assert(Math.abs(swap.at-pausedAt)<.1)
    assert(await page.evaluate(at=>document.querySelector('#watch-stage video').paused && Math.abs(playerPosition()-at)<.2,pausedAt))
    await menu('settings')
    assert.equal(await page.getAttribute('#options [data-quality="480"]','aria-pressed'),'true')
    await menu('languages')
    assert.equal(await page.getAttribute('#options [data-subtitle="off"]','aria-pressed'),'true')
    await choose('[data-extra="0"]')
    await showing('English fixture')
    await menu('languages')
    const chooser=page.waitForEvent('filechooser')
    await choose('[data-import]')
    await (await chooser).setFiles({name:'Local.srt',mimeType:'application/x-subrip',
      buffer:Buffer.from('1\r\n00:00:00,100 --> 00:00:21,500\r\nImported fixture\r\n')})
    await showing('Imported fixture')
    await page.click('.transport [data-cmd=toggle]')
    await page.waitForFunction(at=>playerPosition()>at+.05,pausedAt)
    await menu('settings')
    await choose('[data-quality="360"]')
    await page.waitForFunction(path=>{
      const video=document.querySelector('#watch-stage video')
      return video.currentSrc===path && video.readyState>=2 && !video.paused && !video.seeking && video.currentTime>swaps[1].at
    },url+original)
    await showing('Imported fixture')
    const swaps=await page.evaluate(()=>{teardownPlayer();return window.swaps})
    assert.equal(swaps.length,2)
    assert.equal(swaps[1].quality,'360p')
    assert.equal(swaps[1].paused,false)
    assert(swaps[1].at>=pausedAt)
    assert.deepEqual(errors,[])
    console.log('PASS MP4 quality, position, pause, English and imported subtitles')
  }finally{await page.close()}
}
