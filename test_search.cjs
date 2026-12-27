const assert=require('node:assert/strict')
const path=require('node:path')

module.exports=async function search(browser,url){
  for(const width of [1440,320]){
    const page=await browser.newPage({viewport:{width,height:880}})
    const errors=[],calls=[]
    page.on('pageerror',e=>errors.push(e.message))
    page.setDefaultTimeout(7500)
    const library=[
      {title:'Orbit North',id:'m1',kind:'Movie',year:2024,genres:['Animation']},
      {title:'Orbit Blue',id:'s1',kind:'Series',year:2023,genres:['Anime'],episode:'S01E01'},
      {title:'Orbit East',id:'s2',kind:'Series',year:2012,episode:'S01E01'},
      {title:'Orbit West',id:'m2',kind:'Movie',year:2020,genres:['Animation']}
    ]
    const poster='/anime-cover/a.jpg'
    const replies={
      home:{token:'mock',scanned:1,library,recent:[],saved:{},history:{},sources:[],requests:[],
        streams:{items:[{id:'x',kind:'Stream',title:'Orbit live',source:'Feed'}],sources:[]}},
      stream_anime:[
        {id:201,title:'Orbit North',year:2024,format:'MOVIE',poster},
        {id:202,title:'Orbit Blue',year:2023,format:'TV',aired:2,poster},
        {id:203,adult:true,title:'Orbit South',year:2025,format:'MOVIE',poster},
      ],
      screen:[
        {id:'tt201',title:'Orbit North',year:2024,format:'MOVIE',poster},
        {id:'tt301',title:'Orbit North',year:1970,format:'MOVIE',poster},
        {id:'tt302',title:'Orbit East',year:2012,format:'SERIES',poster},
      ],stream_choices:{rows:[]},picks:[],episode_guide:{}
    }
    await page.route('**/*',async route=>{
      const request=route.request(),address=new URL(request.url()),p=address.pathname
      if(address.origin!==url){errors.push('Unexpected outbound request');return route.abort()}
      if(p.startsWith('/image/')||p.startsWith('/anime-cover/'))return route.fulfill({path:path.join(__dirname,'static/courier.webp')})
      if(!p.startsWith('/api/'))return route.continue()
      const key=p.slice(5)
      calls.push(key)
      if(!Object.hasOwn(replies,key))errors.push('Unexpected API call to '+key)
      if(key==='screen')await new Promise(done=>setTimeout(done,70))
      if(key==='stream_anime'&&request.postDataJSON().query==='Unknown')return route.fulfill({json:[]})
      return route.fulfill({json:replies[key]||{}})
    })
    const chip=type=>page.locator('[data-search-type='+type+']')
    const matches=async ids=>{
      await page.waitForFunction(n=>document.querySelectorAll('#matches [data-show]').length===n&&!document.querySelector('#feedback').textContent.includes('looking…'),ids.length)
      const actual=await page.locator('#matches [data-show]').evaluateAll(els=>els.map(e=>e.dataset.show))
      assert.deepEqual(actual.sort(),ids.sort())
      assert(await page.evaluate(()=>document.body.scrollWidth<=innerWidth))
    }
    const local=async ids=>assert.deepEqual((await page.locator('#local .card').evaluateAll(els=>els.map(e=>e.dataset.id))).sort(),ids.sort())
    await page.goto(url+'/#search')
    if(width<760)assert.equal(await page.locator("#find").evaluate(el=>getComputedStyle(el).borderTopWidth),"0px")
    await chip('anime').click()
    await page.fill('#find input','Orbit')
    await page.press('#find input','Enter')
    await matches(['201','202','203'])
    await local(['m1','s1'])
    assert(!calls.includes('screen')&&!calls.includes('search'))
    assert.equal(await page.locator('#local .stream-cards').count(),0)
    await chip('movie').click()
    await matches(['tt201','tt301','203'])
    await local(['m1','m2'])
    assert.match(page.url(),/#search\?q=Orbit&type=movie$/)
    if(process.env.CUEHOUSE_SHOTS)await page.screenshot({path:path.join(process.env.CUEHOUSE_SHOTS,'search-'+width+'.png')})
    await chip('series').click()
    await matches(['202','tt302'])
    await local(['s1','s2'])
    assert.equal(await chip('adult').count(),0)
    assert.equal(await page.getByText('18+',{exact:true}).count(),0)
    await chip('all').click()
    await matches(['201','202','203','tt301','tt302'])
    assert.equal(await page.locator('#local .stream-cards').count(),1)
    assert.equal(calls.filter(c=>c==='screen').length,1)
    assert.equal(calls.filter(c=>c==='stream_anime').length,1)
    await chip('movie').click()
    await page.locator('[data-show="203"]').click()
    await page.waitForSelector('#watch-stage')
    assert.match(page.url(),/type=movie/)
    await page.click('.watch-title a')
    await matches(['tt201','tt301','203'])
    assert.equal(await chip('movie').getAttribute('aria-pressed'),'true')
    assert.equal(await page.inputValue('#find input'),'Orbit')
    await page.reload()
    await matches(['tt201','tt301','203'])
    await chip('anime').click()
    await page.fill('#find input','Unknown')
    await page.press('#find input','Enter')
    await page.getByText('No catalog matches in Anime. Try All.').waitFor()
    await local([])
    assert.deepEqual(errors,[])
    await page.close()
    console.log('PASS search, catalog types, library filtering and back navigation',width)
  }
}
