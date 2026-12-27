const assert=require('node:assert/strict')
const path=require('node:path')

module.exports=async function shelves(browser,origin){
  for(const width of [1440,820,390,320]){
    const phone=width<=390
    const page=await browser.newPage({viewport:{width,height:880},isMobile:phone,hasTouch:phone})
    page.setDefaultTimeout(6000)
    const errors=[]
    page.on('pageerror',e=>errors.push(e.message))
    const titles=['The Last Courier','Crossing Europa','Final Turn','Blue Hour','Wide Awake','Second Summer','The Lookout','Days in July']
    const library=titles.map((title,i)=>({title,id:'item'+i,kind:i===0?'Series':'Movie',
      episode:i===0?'S01E06':'',year:2026,genres:['Adventure','Drama'],mtime:100-i}))
    const home={library,scanned:1,token:'mock',recent:[],saved:{},history:{item0:{position:660,duration:1560},
      item1:{position:1278,duration:6000}},follows:{},requests:[],sources:[],streams:{sources:[]}}
    const charts=library.map(({title},i)=>({id:i+1,title,year:2026,format:'TV',episodes:12,aired:8,poster:'/anime-cover/'+i+'.jpg'}))
    const fixtures={home,trending:charts,connection_status:{endpoint:'http://127.0.0.1:8181',vpn:true,
      feeds:{total:8,enabled:8,errors:2},indexes:{total:1,errors:0}},connection_test:{endpoint:'http://127.0.0.1:8181',version:'v5.1.0'},
      tv_status:{enabled:true,url:'http://192.168.1.2:19250',paired:false},
      tv_code:{url:'http://192.168.1.2:19250',code:'00123456',expires:Math.floor(Date.now()/1000)+300}}
    await page.route('**/*',route=>{
      const url=new URL(route.request().url()),p=url.pathname
      if(url.origin!==origin){errors.push('Unexpected outbound request');return route.abort()}
      if(p.startsWith('/api/')){
        const key=p.slice(5)
        if(!Object.hasOwn(fixtures,key))errors.push('Unexpected '+key)
        return route.fulfill({json:fixtures[key]||{}})
      }
      if(p.startsWith('/image/')||p.startsWith('/anime-cover/')){
        const n=Number(p.match(/\d+/)[0])
        return route.fulfill({path:path.join(__dirname,['static/courier.webp','site/orbit.webp','site/turnout.webp'][n%3])})
      }
      return route.continue()
    })
    async function fit(label){
      await page.evaluate(()=>document.fonts.ready)
      assert(await page.evaluate(()=>document.body.scrollWidth<=innerWidth),label+' '+width)
      if(process.env.CUEHOUSE_SHOTS)await page.screenshot({animations:'disabled',path:path.join(process.env.CUEHOUSE_SHOTS,label+'-'+width+'.png')})
    }
    await page.goto(origin)
    await page.waitForSelector('#chart-anime .match-card')
    await page.click('[data-days="30"]')
    await page.waitForSelector('#chart-anime .match-card')
    assert.equal(await page.locator('[data-days="30"]').getAttribute('aria-pressed'),'true')
    await page.click('[data-days="7"]')
    await page.waitForSelector('#chart-anime .match-card')
    await page.evaluate(()=>scrollTo(0,0))
    await fit('home')
    if(phone){
      await page.evaluate(()=>scrollTo(0,document.body.scrollHeight))
      assert(await page.evaluate(()=>{
        const tabs=document.querySelectorAll('header nav a')
        return tabs.length===5 && [...tabs].every(a=>{
          const r=a.getBoundingClientRect()
          return r.width>=44 && r.height>=44 && r.bottom<=innerHeight &&
            a.contains(document.elementFromPoint(r.left+r.width/2,r.top+r.height/2))
        })
      }))
      await page.tap('nav a[href="#home"]')
      await page.waitForFunction(()=>scrollY===0)
      await page.tap('nav a[href="#library"]')
      await page.waitForSelector('.collection')
      await fit('library')
      assert(await page.evaluate(()=>[...document.querySelectorAll('[data-action=filter]')].every(b=>b.offsetWidth>=44 && b.offsetHeight>=44)))
      await page.tap('[data-action=filter][data-id=Series]')
      assert.equal(await page.locator('.collection .card').count(),1)
      await page.setViewportSize({width:width===320?568:844,height:width})
      await fit('landscape-library')
      await page.setViewportSize({width,height:880})
      await page.tap('nav a[href="#home"]')
      await page.waitForSelector('.hero')
    }
    await page.click('[data-spot=forward]')
    await page.getByRole('heading',{name:titles[1]}).waitFor()
    await page.click('[data-spot=back]')
    assert.equal(await page.textContent('.hero h1'),titles[0])
    await page.click('#chart-anime [data-slide=forward]')
    await page.waitForFunction(()=>document.querySelector('#chart-anime .rail').scrollLeft>1)
    await page.click('a[href="#discover"]')
    await page.click('[data-category=movie]')
    await page.waitForSelector('#chart-movie .match-card')
    assert.equal(await page.locator('.chart:visible').count(),1)
    await fit('discover')
    if(phone)assert(await page.evaluate(()=>{
      const chips=[...document.querySelectorAll('[data-category]')].map(el=>el.getBoundingClientRect())
      return chips.length===4 && chips.every(r=>r.width>=44 && r.height>=44 && r.top===chips[0].top)
    }))
    await page.click('a[href="#settings"]')
    await page.click('.settings-nav a[href="#connections"]')
    await page.click('[data-test]:enabled')
    await page.getByText(/Connected · qBittorrent/).waitFor()
    await fit('connections')
    await page.click('#connections summary')
    assert.equal(await page.inputValue('[data-port]'),'8181')
    await page.fill('[data-port]','8123')
    assert.equal(await page.textContent('[data-setting]'),'QBIT_URL=http://127.0.0.1:8123')
    await page.click('[data-pair]')
    await page.getByText('00123456').waitFor()
    await fit('pairing')
    fixtures.books={saved:[{id:"test",title:"Audio test book",author:"Author",chapters:[
      {id:"a".repeat(32),title:"First chapter"},{id:"b".repeat(32),title:"Last chapter"}]}]}
    await page.goto(origin+'/#settings')
    await page.waitForSelector('.prefs')
    await fit('chart-settings')
    await page.selectOption('.prefs select','archive')
    await page.click('.prefs a[href="#books"]')
    await page.click('.saved button')
    assert.equal(await page.inputValue('#books form select'),'archive')
    assert.equal(await page.innerText('#books h3'),'First chapter')
    assert.equal(await page.getAttribute('#books [download]','href'),'/listen/test/'+'a'.repeat(32)+'.mp3')
    await fit('audio-library')
    // Exercise the chart-led home independently of a local library.
    home.library=[]
    home.splitChecks=true
    home.languages={dub:'en',sub:'en'}
    home.streams.sources=['North','South · PT'].map((name,i)=>({id:String(i).repeat(32),kind:'index',name}))
    fixtures.title_info={}
    fixtures.episode_guide=[]
    fixtures.stream_anime=charts
    fixtures.picks=[]
    fixtures.stream_choices={rows:[],message:'North · no direct video'}
    await page.goto(origin+'/#home')
    await page.reload()
    await page.waitForSelector('#premiere h1')
    await fit('chart-home')
    await page.click('.feature-nav button:last-child')
    await page.click('[data-feature-play]')
    await page.click(".servers summary")
    await page.waitForSelector('#provider-checks',{state:"attached"})
    await page.getByText('Skipped · language',{exact:false}).waitFor()
    assert.match(await page.innerText('#provider-checks'),/North.*no direct video/)
    await fit('provider-status')
    assert.deepEqual(errors,[])
    await page.close()
    console.log('PASS feature, shelves, browse filters and connection setup',width)
  }
}
