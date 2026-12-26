const {chromium} = require('playwright')
const assert = require('node:assert/strict')
const {pathToFileURL} = require('node:url')
const path = require('node:path')

const cases = {
  retry: ['Lost contact at 38%', 'Found #M03 at 82%', '100% downloaded', 'Resumed at 12:45'],
  ok: ['Still stopped', '100% downloaded', 'Episode 3 is ready', 'Resumed at 12:45'],
  double: ['Two listings, one release', '100% downloaded', 'Resumed at 12:45'],
  feed: ['North Pier is offline', 'Episode 3 just appeared', 'Resumed at 12:45'],
  first: ['First check failed', 'While North Pier was offline', 'Episode 3 is available', 'Resumed at 12:45'],
  wrong: ['Wrong episode'],
  pending: ['Waiting for a file list', 'One video on the list', 'Resumed at 12:45'],
  extra: ['Extra file blocked'],
  extension: ['Unsupported file blocked'],
  broken: ['100% downloaded', 'Video check failed'],
  exhaust: ['Lost contact at 38%', 'Client still offline', 'Still no reply', 'Owner review needed', 'Found #M03 at 82%', 'Resumed at 12:45']
}
;(async () => {
  const browser = await chromium.launch({args:['--disable-gpu', '--disable-webgl']})
  try {
    const url = pathToFileURL(path.join(__dirname, 'System.html')).href
    for (const [width,height] of [[320,640],[360,800],[728,900],[1440,900]]) {
      const page = await browser.newPage({viewport:{width,height}})
      const errors = []
      page.on('pageerror', error=>errors.push(error.message))
      page.on('request', request=>{ if(request.url()!==url) errors.push(request.url()) })
      page.setDefaultTimeout(3000)
      await page.goto(url)
      assert.equal(await page.locator('option').count(), Object.keys(cases).length)
      await page.locator('summary').click()
      assert.ok(await page.locator('details p').first().isVisible())
      await page.locator('summary').click()
      for (const [fixture, expected] of Object.entries(cases)) {
        await page.selectOption('#scenario', fixture)
        await page.locator('#reset').click()
        await page.keyboard.press('Tab')
        const visited = []
        for(let n=0; n<20; n++){
          const [title,count,button,active,fits] = await page.evaluate(()=>[
            document.getElementById('title').textContent,document.getElementById('count').textContent,
            document.getElementById('next').textContent,document.activeElement.id,
            document.documentElement.scrollWidth <= innerWidth
          ])
          assert.ok(fits, fixture+' '+title+' overflow')
          assert.equal(active,'next')
          assert.ok(!visited.includes(title), 'cycle '+title)
          visited.push(title)
          const started=visited.includes('100% downloaded')||visited.includes('Lost contact at 38%')
          const playable=visited.includes('Episode 3 is ready')
          assert.equal(count, (started?'1 download':'0 downloads')+'  ·  '+(playable?'1':'0')+' playable')
          if(!playable)assert.doesNotMatch(button,/Play|Resume/)
          if(title===expected.at(-1))break
          await page.keyboard.press('Enter')
        }
        assert.deepEqual(visited.filter(t=>expected.includes(t)), expected)
        if(['wrong','extra','extension'].includes(fixture)){
          await page.keyboard.press('Enter')
          assert.equal(await page.inputValue('#scenario'),'ok')
          assert.equal(await page.textContent('#title'),'Episode 3 just appeared')
        }
      }
      await page.selectOption('#scenario', 'first')
      await page.click('#next')
      await page.click('#next')
      await page.click('#dismiss')
      assert.equal(await page.textContent('#title'), 'Episode 3 dismissed')
      assert.equal(await page.textContent('#count'), '0 downloads  ·  0 playable')
      assert.equal(await page.isVisible('#dismiss'), false)
      assert.deepEqual(errors, [])
      await page.close()
      console.log(width+'×'+height+': '+Object.keys(cases).length+' offline scenarios passed')
    }
  } finally { await browser.close() }
})().catch(error=>{ console.error(error); process.exitCode=1 })
