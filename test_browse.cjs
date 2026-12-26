const assert=require('node:assert/strict')
const path=require('node:path')

module.exports=async function browse(browser,url){
  for(const width of [1440,320]){
    const page=await browser.newPage({viewport:{width,height:850}})
    const calls=[],errors=[]
    page.setDefaultTimeout(7000)
    page.on('pageerror',e=>errors.push(e.message))
    const library=(await (await page.request.get(url+'/api/catalog')).json())
    const movie=library.find(r=>r.kind==='Movie')
    const home={token:'test',scanned:1,saved:{},library:[{...movie,title:'Winter Night',kind:'Series',episode:'S02E08'}],sources:[],recent:[],requests:[],history:{},streams:{items:[],sources:[]}}
    const anime={id:204,title:'Winter Night Season 2',format:'TV',aired:12,episodes:13,year:2026,
      status:'RELEASING',score:82,genres:['Adventure','Drama'],synopsis:'After crossing the summer sea the expedition returns home.',poster:'/anime-cover/example.jpg'}
    const replies={home,seasons:[{season:1,episodes:[1,3]},{season:2,episodes:[1,2,3]}],
      screen:[{id:'tt033',title:'North Tyne',format:'SERIES',year:2005},{id:'tt014',title:'Winter Night',year:2002,format:'MOVIE',poster:'/screen-cover/'+'b'.repeat(32)}],
      stream_anime:[anime,{...anime,id:203,title:'Winter Night',year:2022,status:'FINISHED'}],
      picks:[{title:'Winter Night S02E12 1080p',quality:'1080p',reason:'S02E12 · 1080p',source:'North',checkable:true,id:'first'}],
      download:{id:'test',state:'transferring',message:'Sent to client'},episode_guide:{8:{season:2,episode:8,title:'A New Chapter'}},progress:{ok:true}}
    await page.route('**/*',async route=>{
      const request=route.request(),address=new URL(request.url())
      if(address.origin!==url){errors.push('Unexpected outbound request');return route.abort()}
      if(address.pathname==='/watch/north')return route.fulfill({status:503,body:''})
      if(address.pathname==='/watch/south')return route.continue({url:url+'/play/'+movie.id})
      if(address.pathname.startsWith('/api/probe/'))return route.continue()
      if(address.pathname.startsWith('/api/')){
        const key=address.pathname.slice(5)
        const body=request.method()==='POST'?request.postDataJSON():{}
        calls.push([key,body])
        if(key==='trending')return route.fulfill({json:[body.kind==='anime'?anime:replies.screen[body.kind==='movie'?1:0]]})
        if(key==='stream_choices'){
          const rows=body.episode===12?['North','South'].map((source,i)=>({source,kind:'Stream',title:body.title,episode:'S02E12',id:source.toLowerCase(),ms:20+i*50,ok:true,language:'Sub',quality:'1080p'})):[]
          return route.fulfill({json:{rows}})
        }
        if(!Object.hasOwn(replies,key))errors.push('Unexpected '+key)
        return route.fulfill({json:replies[key]||{}})
      }
      if(address.pathname.includes('-cover/'))return route.continue({url:url+'/image/'+movie.id})
      return route.continue()
    })
    const fit=async()=>assert(await page.evaluate(()=>document.body.scrollWidth<=innerWidth&&[...document.querySelectorAll('dialog[open]')].every(d=>d.scrollWidth<=d.clientWidth)))
    await page.goto(url+'/#search')
    await page.fill('#find input','Winter Night')
    await page.waitForSelector('.match-card')
    await page.waitForFunction(()=>document.querySelectorAll('.match-card').length===4)
    await fit()
    await page.locator('.match-card').first().click()
    await page.waitForSelector('#best:enabled')
    assert.equal(await page.locator('[data-ep]').count(),12)
    assert.equal(await page.locator('[aria-pressed=true][data-ep]').getAttribute('data-ep'),'12')
    assert.equal(await page.locator('[data-ep="8"] i').count(),1)
    assert(!calls.some(([key])=>key==='download'))
    await page.getByText("A New Chapter").waitFor()
    assert.equal(await page.locator('a[href^="http"]').count(),0)
    await fit()
    await page.click('#overview')
    await page.waitForSelector('.title-view')
    await page.keyboard.press('Escape')
    await page.click('#play-best')
    await page.waitForFunction(()=>document.querySelector('#watch-stage video')?.currentTime>.3)
    await page.getByText('Streaming via VPN · South · Sub').waitFor()
    assert.equal(await page.locator('[data-source-key]:disabled').count(),1)
    await page.waitForFunction(()=>document.querySelector('#watch-stage video')?.src.endsWith('/watch/south'))
    await fit()
    if(process.env.CUEHOUSE_SHOTS)await page.screenshot({path:path.join(process.env.CUEHOUSE_SHOTS,'episodes-'+width+'.png')})
    await page.click('[data-ep="8"]')
    await page.waitForFunction(()=>document.querySelector('#watch-stage video')?.src.includes('/play/')&&document.querySelector('video')?.currentTime>.25)
    assert.equal(await page.locator('#best').count(),0)
    const saved=await page.request.get(url+await page.locator('#download-choice a').getAttribute('href'),{headers:{Range:'bytes=0-99'}})
    assert.equal(saved.status(),206)
    assert.match(saved.headers()['content-disposition'],/^attachment;/)
    assert.equal((await saved.body()).length,100)
    await page.click('#advance')
    await page.getByText('No playable source yet').waitFor()
    assert.equal(await page.locator('#watch-stage video').count(),0)
    await page.fill('#ep-number','12')
    await page.press('#ep-number','Enter')
    await page.waitForSelector('[aria-pressed=true][data-ep="12"]')
    await page.click('#best')
    await page.getByText('Sent to client').waitFor()
    assert.deepEqual(calls.filter(([key])=>key==='download'),[['download',{title:'Winter Night',season:2,episode:12}]])
    await page.goBack()
    await page.locator('[data-show=tt033]').click()
    await page.waitForSelector('#season-menu')
    assert.equal(await page.locator('[data-ep]').count(),3)
    await page.selectOption('#season-menu','1')
    assert.equal(await page.locator('[data-ep]').count(),2)
    assert.equal(await page.locator('[data-ep="2"]').count(),0)
    await page.click('.watch-title a')
    await page.locator('[data-show=tt014]').click()
    await page.waitForSelector('#watch-stage')
    assert.equal(await page.locator('[data-ep]').count(),0)
    await fit()
    await page.click('header nav [href="#home"]')
    await page.waitForFunction(()=>document.querySelectorAll('.chart .match-card').length===3)
    await fit()
    await page.click('#chart-anime .match-card')
    await page.locator('#play-best').waitFor()
    await page.reload()
    await page.locator('#play-best').waitFor()
    await fit()
    assert.deepEqual(errors,[])
    await page.close()
    console.log('PASS poster search, episodes and single download',width)
  }
}
