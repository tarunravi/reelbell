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
    const home={token:'test',library:[{...movie,title:'Winter Night',kind:'Series',episode:'S02E08'}],sources:[],recent:[],requests:[],history:{},streams:{items:[],sources:[]}}
    const anime={id:204,title:'Winter Night Season 2',format:'TV',aired:12,episodes:13,year:2026,
      status:'RELEASING',score:82,genres:['Adventure','Drama'],synopsis:'After crossing the summer sea the expedition returns home.',poster:'/anime-cover/example.jpg'}
    const replies={home,seasons:[{season:1,episodes:[1,3]},{season:2,episodes:[1,2,3]}],
      screen:[{id:'tt033',title:'North Tyne',format:'SERIES',year:2005},{id:'tt014',title:'Winter Night',year:2002,format:'MOVIE',poster:'/screen-cover/'+'b'.repeat(32)}],
      stream_anime:[anime,{...anime,id:203,title:'Winter Night',year:2022,status:'FINISHED'}],
      picks:[{title:'Winter Night S02E12 1080p',quality:'1080p',reason:'S02E12 · 1080p',source:'North',checkable:true,id:'first'}],
      download:{id:'test',state:'transferring',message:'Sent to client'},episode_page:{name:'Test Site',url:'https://tv.invalid/watch/winter-night-season-2/ep-12'}}
    await page.route('**/*',async route=>{
      const request=route.request(),address=new URL(request.url())
      if(address.origin!==url){errors.push('Unexpected outbound request');return route.abort()}
      if(address.pathname.startsWith('/api/probe/'))return route.continue()
      if(address.pathname.startsWith('/api/')){
        const key=address.pathname.slice(5)
        const body=request.method()==='POST'?request.postDataJSON():{}
        calls.push([key,body])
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
    assert.equal(await page.locator('[aria-pressed=true][data-ep]').innerText(),'12')
    await page.getByText('Watch on Test Site',{exact:false}).waitFor()
    assert.equal(await page.locator('[data-ep="8"] i').count(),1)
    assert(!calls.some(([key])=>key==='download'))
    await fit()
    if(process.env.CUEHOUSE_SHOTS)await page.screenshot({path:path.join(process.env.CUEHOUSE_SHOTS,'episodes-'+width+'.png')})
    await page.click('[data-ep="8"]')
    await page.waitForSelector('#audio-options select')
    assert.equal(await page.locator('#best').count(),0)
    await page.click('[data-ep="12"]')
    await page.click('#best')
    await page.getByText('Sent to client').waitFor()
    assert.deepEqual(calls.filter(([key])=>key==='download'),[['download',{title:'Winter Night',season:2,episode:12}]])
    await page.keyboard.press('Escape')
    await page.locator('[data-show=tt033]').click()
    await page.waitForSelector('#season-menu')
    assert.equal(await page.locator('[data-ep]').count(),3)
    await page.selectOption('#season-menu','1')
    assert.equal(await page.locator('[data-ep]').count(),2)
    assert.equal(await page.locator('[data-ep="2"]').count(),0)
    await page.keyboard.press('Escape')
    await page.locator('[data-show=tt014]').click()
    assert.equal(await page.locator('[data-ep]').count(),0)
    await fit()
    assert.deepEqual(errors,[])
    await page.close()
    console.log('PASS poster search, episodes and single download',width)
  }
}
