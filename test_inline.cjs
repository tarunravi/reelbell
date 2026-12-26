// Exercise the player independently of the title page with the generated local movie.
const assert=require('node:assert/strict')

module.exports=async function inlinePlayer(browser,url){
  await playlist(browser,url)
  for(const width of [1440,320]){
    const page=await browser.newPage({viewport:{width,height:820}})
    page.setDefaultTimeout(6000)
    const errors=[]
    page.on('pageerror',e=>errors.push(e.message))
    page.on('request',r=>{if(!r.url().startsWith(url+'/'))errors.push('Nonlocal request')})
    await page.route('**/watch/unavailable',route=>route.fulfill({status:409,body:''}))
    await page.route('**/watch/timeout',async route=>{
      await new Promise(resolve=>setTimeout(resolve,600))
      await route.abort().catch(()=>{})
    })
    await page.route('**/api/progress',route=>route.fulfill({json:{ok:true}}))
    await page.goto(url+'/#library')
    await page.waitForFunction(()=>items.some(e=>e.kind==='Movie'))
    await page.evaluate(()=>{
      main.innerHTML='<section><div id="watch-stage"></div><input id="outside"></section>'
      const stage=document.querySelector('#watch-stage')
      stage.style.maxWidth='860px'
      window.outcome={playing:0,failures:[],next:0,ended:0}
      window.movie=items.find(e=>e.kind==='Movie')
      window.hooks={
        onPlaying:()=>outcome.playing++,
        onFailure:data=>outcome.failures.push(data),
        onNext:()=>outcome.next++,
        onEnded:()=>outcome.ended++
      }
      return openPlayer(movie,1,hooks)
    })
    await page.waitForFunction(()=>outcome.playing===1 && playerPosition()>1.05)
    const fit=()=>page.evaluate(()=>{
      const theater=document.querySelector('#watch-stage #theater')
      if(!theater?.open || theater.matches(':modal'))return false
      const rect=theater.getBoundingClientRect()
      const inside=Array.from(theater.querySelectorAll('.row button,.row .clock')).every(el=>{
        const b=el.getBoundingClientRect()
        return !b.width || (b.left>=rect.left-1 && b.right<=rect.right+1 && b.top>=rect.top-1 && b.bottom<=rect.bottom+1)
      })
      return inside && Math.abs(rect.width*9/16-rect.height)<1 && getComputedStyle(document.documentElement).overflow!=='hidden'
    })
    assert(await fit())
    await page.click('.transport [data-cmd=toggle]')
    await page.waitForFunction(()=>document.querySelector('video').paused)
    await page.fill('#outside','')
    await page.press('#outside','k')
    assert(await page.evaluate(()=>document.querySelector('video').paused))
    await page.click('[data-cmd=settings]')
    await page.click('[data-rate="1.25"]')
    await page.keyboard.press('Escape')
    await page.click('[data-cmd=next]')
    assert.equal(await page.evaluate(()=>outcome.next),1)
    await page.click('[data-cmd=full]')
    await page.waitForFunction(()=>document.fullscreenElement?.matches('.screen'))
    await page.click('[data-cmd=full]')
    await page.waitForFunction(()=>!document.fullscreenElement)
    assert(await fit())
    const at=await page.evaluate(()=>{
      const position=playerPosition()
      openPlayer({id:'unavailable',kind:'Stream',title:'Offline'},position,{
        onFailure:data=>{
          outcome.failures.push(data)
          openPlayer(movie,data.position,hooks)
        }
      })
      return position
    })
    await page.waitForFunction(()=>outcome.playing===2)
    assert.equal(await page.evaluate(()=>outcome.failures[0].position),at)
    assert(await page.evaluate(at=>playerPosition()>=at-.05,at))
    await page.evaluate(()=>{const video=document.querySelector('video');video.currentTime=video.duration-.4})
    await page.waitForFunction(()=>outcome.ended===1)
    await page.evaluate(()=>openPlayer({id:'timeout',kind:'Stream',title:'Stalled'},3,{...hooks,timeoutMs:100}))
    await page.waitForFunction(()=>outcome.failures.length===2)
    assert.match(await page.evaluate(()=>outcome.failures[1].message),/timed out/)
    assert(await page.evaluate(()=>{
      const at=teardownPlayer()
      main.replaceChildren()
      return at===3 && !theater.open && theater.parentElement===document.body && !theater.querySelector('video').src
    }))
    await page.evaluate(()=>openPlayer(movie,0))
    await page.waitForFunction(()=>theater.matches(':modal') && theater.querySelector('video').currentTime>.2)
    await page.keyboard.press('Escape')
    await page.waitForFunction(()=>!theater.open)
    assert.equal(await page.evaluate(()=>outcome.failures.length),2)
    assert.deepEqual(errors,[])
    await page.close()
    console.log('PASS inline controls, failover, timeout, end and modal recovery',width)
  }
}

// A synthetic VOD master with two audio choices and WebVTT under the same opaque paths as the relay.
async function playlist(browser,url){
  const fs=require('node:fs'), path=require('node:path')
  const {execFileSync}=require('node:child_process')
  const dir=fs.mkdtempSync(path.join(require('node:os').tmpdir(),'cuehouse-playlist-'))
  const page=await browser.newPage({viewport:{width:1200,height:800}})
  const id='a'.repeat(32), prefix=url+'/hls/'+id+'/'
  const errors=[], writes=[], requested=[]
  const file=n=>String(n).padStart(32,'0')
  try{
    const generate=(n,input,codec)=>execFileSync('ffmpeg',[
      '-v','error','-f','lavfi','-i',input,'-t','10',...codec,'-threads','2',
      '-f','hls','-hls_time','2','-hls_playlist_type','vod',
      '-hls_segment_filename',String(n)+'%031d.bin',file(n)+'.m3u8'
    ],{cwd:dir})
    generate(1,'testsrc2=s=320x180:r=24',['-c:v','libx264','-g','48'])
    generate(2,'sine=frequency=440',['-c:a','aac'])
    generate(3,'sine=frequency=330',['-c:a','aac'])
    const files=new Map(fs.readdirSync(dir).map(f=>[f,fs.readFileSync(path.join(dir,f))]))
    files.set('master.m3u8',[
      '#EXTM3U',
      '#EXT-X-MEDIA:TYPE=AUDIO,GROUP-ID="au",NAME="Japanese",LANGUAGE="ja",DEFAULT=YES,AUTOSELECT=YES,URI="'+file(2)+'.m3u8"',
      '#EXT-X-MEDIA:TYPE=AUDIO,GROUP-ID="au",NAME="English",LANGUAGE="en",DEFAULT=NO,AUTOSELECT=YES,URI="'+file(3)+'.m3u8"',
      '#EXT-X-MEDIA:TYPE=SUBTITLES,GROUP-ID="sub",NAME="English",LANGUAGE="en",DEFAULT=NO,AUTOSELECT=NO,URI="'+file(4)+'.m3u8"',
      '#EXT-X-STREAM-INF:BANDWIDTH=800000,CODECS="avc1.64000c,mp4a.40.2",AUDIO="au",SUBTITLES="sub"',
      file(1)+'.m3u8',''
    ].join('\n'))
    files.set(file(4)+'.m3u8','#EXTM3U\n#EXT-X-TARGETDURATION:10\n#EXTINF:10,\n'+file(5)+'.bin\n#EXT-X-ENDLIST\n')
    files.set(file(5)+'.bin','WEBVTT\n\n00:00:00.100 --> 00:00:09.500\nTest subtitle\n')
    page.setDefaultTimeout(8500)
    page.on('pageerror',e=>errors.push(e.message))
    await page.route('**/*',route=>{
      const request=route.request(), target=request.url()
      if(!target.startsWith(url+'/')){
        errors.push('Nonlocal request')
        return route.abort()
      }
      if(target===url+'/api/progress'){
        writes.push(request.postDataJSON())
        return route.fulfill({json:{ok:true}})
      }
      if(target===url+'/other.bin'){
        errors.push('Requested a segment outside this stream')
        return route.abort()
      }
      if(!target.startsWith(prefix))return route.continue()
      const key=target.slice(prefix.length)
      requested.push(key)
      if(key==='caption-1.vtt')return route.fulfill({status:409,body:''})
      if(!files.has(key)){
        errors.push('Unregistered playlist request')
        return route.abort()
      }
      const contentType=key.endsWith('.vtt')?'text/vtt':key.endsWith('.bin')?'application/octet-stream':'application/vnd.apple.mpegurl'
      return route.fulfill({contentType,body:files.get(key)})
    })
    await page.goto(url+'/#library')
    await page.waitForFunction(()=>items.length)
    await page.evaluate(id=>{
      main.innerHTML='<div id="watch-stage"></div>'
      window.vod={id,kind:'Stream',title:'Test VOD',hls:true}
      window.failures=[]
      window.hooks={onFailure:e=>failures.push(e),onPlaying:({position})=>window.started=position}
      return openPlayer(vod,2,hooks)
    },id)
    await page.waitForFunction(()=>failures.length || (window.started!==undefined && playerPosition()>2.1))
    assert.deepEqual(await page.evaluate(()=>failures),[])
    assert(await page.evaluate(()=>Math.abs(started-2)<.5))
    assert(requested.includes('master.m3u8') && requested.some(f=>f.endsWith('.bin')))
    await page.click('[data-cmd=languages]')
    await page.click('[data-audio="1"]')
    await page.waitForSelector('[data-audio="1"][aria-pressed=true]',{state:'attached'})
    await page.click('[data-cmd=languages]')
    await page.click('[data-subtitle="0"]')
    await page.waitForFunction(()=>Array.from(document.querySelector('video').textTracks)
      .some(t=>t.mode==='showing' && t.cues?.length))
    await page.click('.transport [data-cmd=toggle]')
    await page.waitForFunction(()=>document.querySelector('video').paused)
    await page.evaluate(()=>{
      const seek=document.querySelector('#seek')
      seek.value='7'
      seek.dispatchEvent(new Event('input'))
      seek.dispatchEvent(new Event('change'))
    })
    await page.waitForFunction(()=>Math.abs(document.querySelector('video').currentTime-7)<.1)
    assert(await page.evaluate(()=>Math.abs(teardownPlayer()-7)<.1 && !theater.querySelector('video').src))
    await page.waitForFunction(()=>Math.abs(state.history[vod.id].position-7)<.1)
    // Use different advertised variant sizes for the same small generated fixture.
    // A 720p selection must not request the 1080p variant, even when it appears first.
    requested.length=0
    files.set('master.m3u8',[
      '#EXTM3U',
      '#EXT-X-MEDIA:TYPE=AUDIO,GROUP-ID="au",NAME="Japanese",LANGUAGE="ja",DEFAULT=YES,AUTOSELECT=YES,URI="'+file(2)+'.m3u8"',
      ...[['1920x1080',1800000,6],['1280x720',800000,1],['640x360',350000,7]].flatMap(([size,rate,key])=>[
        '#EXT-X-STREAM-INF:RESOLUTION='+size+',BANDWIDTH='+rate+',CODECS="avc1.64000c,mp4a.40.2",AUDIO="au"',
        file(key)+'.m3u8'
      ]),''
    ].join('\n'))
    files.set(file(7)+'.m3u8',files.get(file(1)+'.m3u8'))
    files.set('caption-0.vtt','WEBVTT\n\n00:00:00.100 --> 00:00:09.500\nEspañol\n')
    files.set('caption-2.vtt','WEBVTT\n\n')
    files.set('caption-3.vtt','WEBVTT\n\n00:00:00.100 --> 00:00:09.500\nEnglish dialogue\n')
    await page.evaluate(()=>{
      window.subbed={...vod,quality:'720p',language:'Sub',captions:[
        {language:'spa',label:'Spanish'},{language:'eng',label:'English'},
        {language:'eng',label:'English 2'},{language:'eng',label:'English 3'}
      ]}
      return openPlayer(subbed,1,hooks)
    })
    const visibleCue=text=>page.waitForFunction(text=>Array.from(document.querySelector('video').textTracks)
      .some(t=>t.mode==='showing' && t.activeCues?.[0]?.text===text),text)
    await visibleCue('English dialogue')
    assert.deepEqual(requested.filter(k=>k.endsWith('.vtt')),['caption-1.vtt','caption-2.vtt','caption-3.vtt'])
    assert(requested.includes(file(1)+'.m3u8') && !requested.includes(file(6)+'.m3u8'))
    await page.click('[data-cmd=languages]')
    await page.click('[data-subtitle="0"]')
    await visibleCue('Español')
    await page.click('[data-cmd=languages]')
    await page.click('[data-subtitle="off"]')
    assert.equal(await page.locator('video track').count(),0)
    await page.click('[data-cmd=settings]')
    assert.deepEqual(await page.locator('[data-quality]').allTextContents(),['Auto','1080p','720p','360p'])
    await page.click('[data-quality="360"]')
    await page.waitForFunction(suffix=>performance.getEntriesByType('resource').some(r=>r.name.endsWith(suffix)),file(7)+'.m3u8')
    assert(requested.includes(file(7)+'.m3u8'))
    await page.click('[data-cmd=settings]')
    assert.equal(await page.getAttribute('[data-quality="360"]','aria-pressed'),'true')
    await page.click('[data-quality="0"]')
    await page.evaluate(()=>openPlayer({...subbed,language:'Dub'},0,hooks))
    await page.waitForFunction(()=>document.querySelector('video').currentTime>.15)
    assert.equal(await page.locator('video track').count(),0)
    await page.evaluate(()=>teardownPlayer())
    assert.deepEqual(await page.evaluate(()=>failures),[])
    files.set('master.m3u8','#EXTM3U\n#EXT-X-TARGETDURATION:10\n#EXTINF:10,\n/other.bin\n#EXT-X-ENDLIST\n')
    await page.evaluate(()=>openPlayer(vod,3,hooks))
    await page.waitForFunction(()=>failures.length>0)
    assert.deepEqual(await page.evaluate(()=>failures.map(e=>e.position)),[3])
    await page.evaluate(()=>teardownPlayer())
    assert(writes.some(w=>w.id===id && Math.abs(w.position-7)<.1))
    assert.deepEqual(errors,[])
    console.log('PASS HLS VOD playback, quality cap, alternate audio, embedded and sidecar subtitles, resume, seek, progress and teardown')
  } finally {
    await page.close()
    fs.rmSync(dir,{force:true,recursive:true})
  }
}
