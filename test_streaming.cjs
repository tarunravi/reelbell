// Mock only the streaming directory. Playback uses the local synthetic MP4 from test_browser.cjs.
const assert=require('node:assert/strict')
const path=require('node:path')

module.exports=async function streamingFlows(browser,url){
  for(const width of [1440,320]){
    const page=await browser.newPage({viewport:{width,height:800}})
    page.setDefaultTimeout(7500)
    const errors=[],calls=[]
    const library=await (await page.request.get(url+'/api/catalog')).json()
    const movie=library.find(row=>row.kind==='Movie')
    const streams={sources:[],items:[]}
    const home={token:'mock',scanned:1,library:[],requests:[],sources:[],history:{},recent:[],saved:{},streams}
    const status={vpn:true,checked:Math.floor(Date.now()/1000),sites:[
      {name:'Evening <TV>',domain:'evening.invalid',address:'https://evening.invalid/home',kind:'Anime',status:'responded',code:200,ms:157},
      {name:'Film studio',domain:'film.invalid',address:'https://film.invalid/',kind:'Movies',status:'timeout',code:null,ms:4012}
    ]}
    const id='b'.repeat(32)
    page.on('pageerror',e=>errors.push(e.message))
    await page.route('**/*',async route=>{
      const req=route.request()
      if(!req.url().startsWith(url+'/')){
        errors.push('Unexpected external request')
        return route.abort()
      }
      const pathname=new URL(req.url()).pathname
      if(pathname==='/watch/'+id||pathname==='/watch/sample')return route.continue({url:url+'/play/'+movie.id})
      if(!pathname.startsWith('/api/'))return route.continue()
      const endpoint=pathname.slice(5)
      calls.push(endpoint)
      const post=req.method()==='POST'
      const body=post?req.postDataJSON():{}
      if(post && req.headers()['x-cuehouse']!==home.token)errors.push('Missing CSRF token')
      const reply=json=>route.fulfill({json})
      switch(endpoint){
        case 'home':return reply(home)
        case 'streams':return reply(streams)
        case 'stream_status':return reply(status)
        case 'screen':case 'stream_anime':return reply([])
        case 'stream_check':return reply({vpn:false,checked:0,sites:[]})
        case 'stream_add':
          assert.equal(body.kind,'feed')
          if(body.name==='Fail')return route.fulfill({status:409,json:{error:'Invalid feed'}})
          streams.sources.push({id:'feed',name:body.name,kind:'feed',count:1})
          streams.items.push({id,title:'Solstice',source:body.name,kind:'Stream',episode:'',year:''})
          return reply(streams.sources[0])
        case 'stream_refresh':
          streams.items[0].title='Solstice Remastered'
          return reply(streams.sources[0])
        case 'stream_remove':
          streams.sources=[]
          streams.items=[]
          return reply({ok:true})
        case 'progress':home.history[body.id]=body;return reply({ok:true})
        default:errors.push('Unexpected API '+endpoint);return reply({})
      }
    })
    const fit=async()=>assert(await page.evaluate(()=>document.body.scrollWidth<=innerWidth),'Overflow at '+width)
    await page.goto(url+'/#streaming')
    await page.getByText('VPN connected').waitFor()
    await page.getByText('Evening <TV>').waitFor()
    assert.equal(await page.locator('#stream-directory a').count(),0)
    assert.equal(await page.locator("#web-sites").count(),0)
    assert.equal(await page.locator('#streaming a[href^="http"],#streaming iframe').count(),0)
    assert(!calls.includes('stream_check'))
    await fit()
    await page.click('[data-stream=sample]')
    await page.waitForFunction(()=>document.querySelector('video')?.currentTime>.2)
    await page.keyboard.press('Escape')
    await page.waitForSelector('#theater',{state:'hidden'})
    assert(!calls.includes('progress'))
    await page.fill('#site-filter','EVENING')
    assert.equal(await page.locator('.stream-site').count(),1)
    await page.evaluate(()=>Object.defineProperty(navigator,'clipboard',{value:{writeText:value=>window.copied=value}}))
    await page.click('[data-stream=copy]')
    assert.equal(await page.evaluate(()=>window.copied),'https://evening.invalid/home')
    await page.fill('#site-filter','movies')
    await page.getByText('Film studio').waitFor()
    await page.getByText('Timed out',{exact:true}).waitFor()
    await page.fill('#site-filter','none')
    await page.getByText('No matching sites.').waitFor()
    await page.fill('#site-filter','')
    assert.equal(await page.locator('.stream-site').count(),2)
    await page.click('[data-stream=add]')
    await page.fill('#stream-add input[name=name]','Fail')
    await page.selectOption('#stream-add select','feed')
    await page.fill('#stream-add input[name=url]','https://fixture.invalid/feed?private=internal')
    await page.click('#stream-add .primary')
    await page.getByText('Invalid feed').waitFor()
    await fit()
    await page.fill('#stream-add input[name=name]','Midnight')
    await page.click('#stream-add .primary')
    await page.waitForSelector('.stream-card')
    assert.equal(await page.inputValue('#stream-add input[name=url]'),'')
    await page.click('.stream-manage summary')
    await page.click('[data-stream=refresh]')
    await page.getByText('Solstice Remastered').waitFor()
    await fit()
    if(process.env.CUEHOUSE_SHOTS)await page.screenshot({path:path.join(process.env.CUEHOUSE_SHOTS,'streaming-'+width+'.png'),fullPage:true})
    await page.click('a[href="#search"]')
    await page.fill('#find input','SoLsTiCe')
    await page.click('#local [data-stream=play]')
    await page.waitForFunction(()=>document.querySelector('video')?.currentTime>.2)
    await page.keyboard.press('Escape')
    await page.waitForSelector('#theater',{state:'hidden'})
    await page.click('nav a[href="#settings"]')
    await page.click('.settings-nav a[href="#streaming"]')
    await page.getByText('VPN connected').waitFor()
    await page.click('.stream-manage summary')
    await page.click('[data-stream=remove]')
    assert(!calls.includes('stream_remove'))
    await page.click('[data-stream=keep]')
    await page.click('[data-stream=remove]')
    await page.click('[data-stream=confirm]')
    await page.waitForSelector('.stream-card',{state:'detached'})
    await page.click('[data-stream=check]')
    await page.getByText('VPN unavailable').waitFor()
    assert.equal(await page.locator('.stream-site').count(),0)
    assert.deepEqual(errors,[])
    await page.close()
    console.log('PASS Streaming',width)
  }
}
