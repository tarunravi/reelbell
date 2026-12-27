// Phone watch page using a disposable episode, long labels and simulated iPhone fullscreen limits.
const assert=require('node:assert/strict')
const path=require('node:path')

module.exports=async function mobileWatch(browser,url){
  for(const width of [320,390]){
    const page=await browser.newPage({viewport:{width,height:width===320?568:844},hasTouch:true,isMobile:true})
    page.setDefaultTimeout(6000)
    const errors=[]
    page.on('pageerror',e=>errors.push(e.message))
    await page.addInitScript(()=>Object.defineProperty(document,'fullscreenEnabled',{value:false}))
    const series={id:101,format:'TV',title:'Summer Night and the Long Journey Home',aired:1180,episodes:1180,year:2026}
    const stream={source:'Northern Coast',kind:'Stream',title:series.title,episode:'S01E163',id:'b'.repeat(32),ok:true,ms:87,language:'Sub · PT',quality:'720p'}
    const mocks={stream_anime:[series],episode_guide:{163:{season:1,episode:163,title:'A New Beginning'}},picks:[],
      stream_choices:{rows:[stream]},subtitles:[],progress:{ok:true}}
    await page.route('**/*',route=>{
      const request=new URL(route.request().url())
      if(request.origin!==url){errors.push('Unexpected external request');return route.abort()}
      const key=request.pathname.slice(5)
      if(request.pathname.startsWith('/api/') && Object.hasOwn(mocks,key))return route.fulfill({json:mocks[key]})
      return route.continue()
    })
    const shot=async(name)=>{
      if(process.env.CUEHOUSE_SHOTS)await page.screenshot({path:path.join(process.env.CUEHOUSE_SHOTS,'watch-'+name+'-'+width+'.png')})
    }
    const fit=async()=>{
      assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth))
      assert(await page.evaluate(()=>[...document.querySelectorAll('#watch-page button,#watch-page input,#watch-page select')].every(el=>{
        const r=el.getBoundingClientRect()
        return !r.width || r.left>=0 && r.right<=innerWidth+1
      })))
    }
    try{
      await page.goto(url+'/#watch?show=101&q=Summer+Night&s=1&ep=163')
      await page.waitForSelector('#play-best')
      await fit()
      await page.tap(".servers summary")
      assert(await page.evaluate(()=>[...document.querySelectorAll('#episode-jump,#ep-number,#recheck,#overview,#advance,#previous,#episodes button')].every(el=>el.getBoundingClientRect().height>=44)))
      await page.tap(".servers summary")
      await page.tap('#episode-jump')
      await page.waitForFunction(()=>document.querySelector('#ep-number').getBoundingClientRect().bottom<innerHeight)
      assert(await page.evaluate(()=>getComputedStyle(document.querySelector('#ep-number')).fontSize==='16px'))
      await page.tap('[data-ep="163"]')
      await page.waitForFunction(()=>document.querySelector('#watch-stage video')?.readyState>=2)
      await page.tap('.transport [data-cmd=toggle]')
      await page.waitForFunction(()=>document.querySelector('video').paused)
      await fit()
      assert(await page.evaluate(()=>[...document.querySelectorAll('.row button')].every(el=>{
        const r=el.getBoundingClientRect()
        return !r.width || (r.width>=44 && r.height>=44 && document.elementFromPoint(r.x+r.width/2,r.y+r.height/2)?.closest('button')===el)
      })))
      await shot('portrait')
      await page.tap('[data-cmd=settings]')
      const sheet=page.locator('.player-sheet[open]')
      assert(await sheet.evaluate(el=>el.clientHeight>220 && el.getBoundingClientRect().bottom<=innerHeight+1))
      await shot('settings')
      await page.tap('[data-rate="1.25"]')
      await page.tap('[data-dismiss]')
      assert.equal(await page.evaluate(()=>document.querySelector('video').playbackRate),1.25)
      await page.tap('[data-cmd=languages]')
      await sheet.waitFor()
      await page.tap('[data-subtitle=off]')
      assert.equal(await sheet.count(),0)
      await page.tap('[data-cmd=full]')
      await page.waitForSelector('.window-player')
      await page.setViewportSize({width:812,height:375})
      assert(await page.evaluate(()=>{
        const rect=document.querySelector('video').getBoundingClientRect()
        return rect.left===0 && rect.top===0 && rect.width===innerWidth && rect.height===innerHeight
      }))
      await shot('landscape')
      await page.tap('[data-cmd=full]')
      await page.waitForSelector('#theater.inline-player')
      await fit()
      await page.tap('[data-cmd=settings]')
      await page.keyboard.press('Escape')
      assert.equal(await sheet.count(),0)
      assert.deepEqual(errors,[])
      console.log('PASS phone episodes, touch targets, settings sheet, immersive fallback and rotation',width)
    }finally{await page.close()}
  }
}
