// Install Playwright outside the artifact and set NODE_PATH to its node_modules.
const assert=require('node:assert/strict')
const {chromium}=require('playwright')
const {pathToFileURL}=require('node:url')
const path=require('node:path')
;(async()=>{
 const browser=await chromium.launch({args:['--disable-gpu']})
 try{
 for(const [width,height] of [[1440,900],[390,844],[1920,1080],[320,640],[768,1024]]){
 const page=await browser.newPage({viewport:{width,height}})
 const errors=[],outside=[]
 page.on('pageerror',e=>errors.push(e.message))
 page.on('request',r=>{if(!/^(file:|data:|http:\/\/127\.0\.0\.1:17541\/)/.test(r.url()))outside.push(r.url())})
 page.setDefaultTimeout(2500)
 await page.goto(process.env.MATINEE_URL||pathToFileURL(path.join(__dirname,'index.html')).href)
 const click=name=>page.getByRole('button',{name,exact:true}).click()
 const key=k=>page.keyboard.press(k),enter=()=>key('Enter')
 const dialog=page.locator('dialog')
 const see=async str=>assert.ok((await dialog.innerText()).includes(str),await dialog.innerText())
 const size=async()=>assert.ok(await page.evaluate(()=>[document.documentElement,...document.querySelectorAll('dialog[open]')].every(x=>x.scrollWidth<=x.clientWidth+1)),width+' overflow')
 await size()
 await key('ArrowRight');await key('ArrowRight');await enter()
 assert.equal(await page.locator('h1').innerText(),'Search')
 await page.keyboard.type('Red Interval');await key('ArrowDown');await enter()
 await see('Red Interval');await see('Available to request'.toUpperCase());await size()
 await enter();await see('North Pier + Lantern');await size()
 for(const stage of ['Requested','Downloading','Needs attention','Resuming','Importing','Ready to play']){
 await enter();await see(stage);await size()
 assert.match(await dialog.textContent(),/qBittorrent · #M02/)
 if(stage==='Needs attention'){
 await key('Escape');await click('Requests •');await page.locator('.row').click()
 await see('Needs attention');await dialog.locator('summary').click();await see('#M02')
 await dialog.locator('.primary').focus()
 }
 }
 await enter();await key('ArrowRight');await key('ArrowRight');await enter()
 await key('ArrowRight');await enter();await see('English');await size()
 await key('Escape');await see('Resume 0:1');await key('Escape')
 await click('Library');await size();await page.locator('.poster').filter({hasText:'Red Interval'}).click()
 await enter();await see('English');await key('Escape');await key('Escape')
 await click('Feeds');await size();await click('+ Add feed');await page.locator('#url').fill('broken');await click('Test feed');await see('Test failed')
 await page.locator('#url').fill('https://demo.invalid/rss');await click('Test feed');await click('Save feed')
 await page.locator('.feed').last().getByText('Remove').click();await click('Remove feed')
 for(let i=0;i<2;i++)await page.getByRole('button',{name:'Disable'}).first().click()
 await click('Search');await page.locator('#find').fill('Ochre');assert.match(await page.locator('#results').innerText(),/No matches/)
 await click('Feeds');await page.getByRole('button',{name:'Enable'}).first().click()
 await click('Home');await page.locator('.p4').click();await enter();await dialog.getByText(/4K · 8.4/).click();await click('Cancel request')
 await page.locator('.p5').click();await click('E3');await dialog.locator('.primary').click();await see('E3')
 assert.deepEqual(errors,[]);assert.deepEqual(outside,[])
 console.log(width,height,'passed');await page.close()
 }
 }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1})
