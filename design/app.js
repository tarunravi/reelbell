const titles=[
 ['The Quiet Cape','Mystery','An island keeper sees a signal from a lighthouse that went dark thirty years ago.',106],
 ['Evergreen Mile','Adventure','A botanist follows a vanished railway through the northern forest.',94],
 ['Red Interval','Thriller','One night in a station where the clocks run backwards.',112],
 ['A Sea of Lilac','Drama','Two sisters set sail with a camera and a borrowed compass.',89],
 ['Ochre Road','Western','A mapmaker crosses the salt flats to find her childhood home.',101],
 ['Orbit Seven','Science fiction','Six radio dispatches from the last observatory beyond Saturn.',42],
 ['Canvas Moon','Family','A tiny travelling theatre pitches its tent in an enchanted forest.',86],
 ['After the Ferry','Romance','Two strangers miss the last boat out of the city.',97]
]
let page='Home',current=0,query='',feeds=['North Pier','Lantern'].map((name,id)=>({name,id,on:true})),next=2
const jobs={},library=new Set([0,1,3,5,7]),times={1:1530,3:2658,5:920},tracks={},episodes={5:2}
const main=document.querySelector('main'),header=document.querySelector('header'),modal=document.querySelector('dialog')
const esc=x=>String(x).replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('"','&quot;')
const b=(label,action,cls='')=>`<button class="${cls}" onclick="${action}">${label}</button>`
const clock=s=>Math.floor(s/60)+':'+String(s%60).padStart(2,'0')
const total=i=>titles[i][3]*60
const ep=i=>i===5?'S1 · E'+episodes[i]+'  ·  ':''
const sources=()=>feeds.filter(f=>f.on&&f.id<2)
const visible=i=>library.has(i)||jobs[i]||sources().length
const status=i=>library.has(i)?times[i]?'Resume':'Ready to play':jobs[i]?.stage||'Available to request'
const art=(i,w=false)=>'<div class="art">'+printArt(i,w)+'</div>'
const all=()=>titles.map((_,i)=>i)
const bar=(p)=>`<div class="meter"><div style="width:${p}%"></div></div>`
function card(i,landscape=false){
 const [name]=titles[i],pos=times[i]||0
 return b(art(i,landscape)+`<span class="cover">${name}</span>`+(landscape?bar(100*pos/total(i)):'')+`<span class="caption">${landscape?ep(i)+Math.ceil((total(i)-pos)/60)+' min left':status(i)}</span>`,landscape?'play('+i+')':'detail('+i+')',landscape?'still':'poster p'+i)
}
function grid(ids,wide=false){return ids.length?`<div class="grid ${wide?'wide':''}">${ids.map(i=>card(i,wide)).join('')}</div>`:'<p>No titles here yet.</p>'}
function go(p){
 if(modal.open)modal.close()
 page=p;query='';render();scrollTo(0,0)
 if(p==='Search')document.querySelector('#find').focus()
 else header.querySelector('.active')?.focus({preventScroll:true})
}
function metadata(i){return `<p class="meta">${2026-i%4} &nbsp; · &nbsp; ${titles[i][1]} &nbsp; · &nbsp; ${i===5?'Limited series · 6 episodes':titles[i][3]+' min'}</p>`}
function action(i){
 if(library.has(i))return b('▶ &nbsp; '+(times[i]?'Resume '+clock(times[i]):'Play now'),'play('+i+')','primary')
 return jobs[i]?b('View request','queue('+i+')','primary'):sources().length?b('Choose release','choose('+i+')','primary'):'<p>No active source</p>'
}
function render(){
 header.innerHTML=b('<em>◒</em> Reelbell',"go('Home')",'brand')+'<nav>'+['Home','Search','Library','Requests','Feeds'].map(p=>b(p+(p==='Requests'&&Object.values(jobs).some(j=>j.stage==='Needs attention')?' •':''),"go('"+p+"')",p===page?'active':'')).join('')+'</nav>'+b('Guide','guide()','guide')
 const active=all().filter(i=>times[i])
 switch(page){
 case 'Home':
 main.innerHTML=`<section class="hero">${art(0,true)}<div class="copy"><small>Tonight’s feature</small><h1>The Quiet Cape</h1>${metadata(0)}<p>${titles[0][2]}</p><div class="actions">${action(0)}${b('Details','detail(0)')}</div></div></section><article>${active.length?'<h2>Continue watching</h2>'+grid(active,true):''}<h2>In the programme</h2>${grid([2,5,4,6,7,0,3,1].filter(visible))}</article>`;break
 case 'Search':main.innerHTML='<article><h1>Search</h1><input id="find" aria-label="Search titles" placeholder="Title or genre" oninput="search(this.value)"><p>Library and enabled feeds</p><section id="results"></section></article>';search('');break
 case 'Library':main.innerHTML='<article><small>Ready to play</small><h1>Library</h1>'+grid([...library].reverse())+'</article>';break
 case 'Requests':main.innerHTML='<article><h1>Requests</h1>'+(Object.keys(jobs).map(i=>b(titles[i][0]+' &nbsp; · &nbsp; '+status(+i)+' →','queue('+i+')','row')).join('')||'<p>Choose a release from a title to follow it here.</p>')+'</article>';break
 case 'Feeds':main.innerHTML='<article><small>Owner controls · Fixtures only</small><h1>Feeds</h1><p>Only enabled feeds contribute new releases. Disabling keeps existing requests and local films.</p>'+b('+ Add feed','add()','primary')+feeds.map(f=>`<section class="feed"><h2>${esc(f.name)}</h2><p>${!f.on?'Disabled':f.id<2?'Last checked '+(3+f.id*5)+' min ago · 3 titles':'Checked just now · Empty test feed'}</p><div class="actions">${b('Test','testFeed('+f.id+')')}${b(f.on?'Disable':'Enable','toggle('+f.id+')')}${b('Remove','removeFeed('+f.id+')')}</div></section>`).join('')+'</article>'
 }
}
function search(q){query=q;const ids=all().filter(i=>visible(i)&&titles[i].slice(0,2).join(' ').toLowerCase().includes(q.trim().toLowerCase()));document.querySelector('#results').innerHTML=ids.length?grid(ids):'<p>No matches in your library or enabled feeds.</p>'}
let back,playing=false,originAction
function restoreOrigin(){
 const items=[...document.querySelectorAll('header button,main button')]
 const origin=items.find(el=>el.getAttribute('onclick')===originAction)
 ;(origin||header.querySelector('.active'))?.focus({preventScroll:true})
}
function show(html,prev,player=false){
 if(!modal.open)originAction=document.activeElement.getAttribute("onclick")
 playing=false;back=prev
 modal.className=player?'player':''
 modal.innerHTML=b(prev?'← Back':'Close ×','leave()','close')+html
 if(!modal.open)modal.showModal()
 modal.scrollTop=0
 ;(modal.querySelector('.primary,input')||modal.querySelector('button')).focus({preventScroll:true})
}
function leave(){playing=false;if(back)back();else{modal.close();restoreOrigin()}}
modal.oncancel=e=>{e.preventDefault();leave()}
function detail(i){
 current=i
 show(art(i,true)+`<section class="body"><small>${status(i)}</small><h2>${titles[i][0]}</h2>${metadata(i)}<p>${titles[i][2]}</p>${i===5?'<p>Season 1 · Choose an episode</p><div class="actions">'+[1,2,3,4,5,6].map(n=>b('E'+n,'episode('+n+')',episodes[5]===n?'active':'')).join('')+'</div>':''}<div class="actions">${action(i)}${times[i]?b('Start over','times['+i+']=0;play('+i+')'):''}</div></section>`)
}
const marks={2:920}
function episode(n){marks[episodes[5]]=times[5];episodes[5]=n;times[5]=marks[n]||0;refresh();detail(5)}
function choose(i){
 const src=sources()
 show(`<small>${titles[i][0]}</small><h2>Choose a release</h2><p>Matched by exact title and year (${2026-i%4}). Identical release IDs appear once.</p>`+
 b('1080p · 2.1 GB · H.264<br><span>'+src.map(f=>f.name).join(' + ')+' · Direct play</span>','request('+i+',0)','row primary')+
 (src.some(f=>f.id===0)?b('4K · 8.4 GB · HEVC<br><span>North Pier · Compatible device required</span>','request('+i+',1)','row'):'')+'<p>Choosing a version starts a simulated request.</p>',()=>detail(i))
}
function refresh(){
 const idx=[...document.querySelectorAll('header button, main button, main input')].indexOf(document.activeElement)
 render();if(page==='Search'){document.querySelector('#find').value=query;search(query)}
 if(!modal.open&&idx>=0)document.querySelectorAll('header button, main button, main input')[idx]?.focus({preventScroll:true})
}
function request(i,k){jobs[i]={stage:'Requested',k,src:sources().filter(f=>!k||!f.id).map(f=>f.name).join(' + ')};refresh();queue(i)}
function advance(i){
 const j=jobs[i]
 j.stage={'Requested':'Downloading','Downloading':'Needs attention','Needs attention':'Resuming','Resuming':'Importing','Importing':'Ready to play'}[j.stage]
 if(j.stage==='Ready to play')library.add(i)
 refresh();queue(i)
}
function queue(i){
 const j=jobs[i],s=j.stage
 const [p,desc,label]={
 'Requested':[0,'Waiting in the queue.','Start transfer'],
 'Downloading':[38,'38% downloaded · 12 MB/s','Simulate interruption'],
 'Needs attention':[38,'Connection lost at 38%. Retry checks the existing transfer first.','Retry'],
 'Resuming':[82,'Reconnected to the same transfer · 82%','Finish transfer'],
 'Importing':[100,'Download complete. Checking the file and adding it to your library.','Verify import'],
 'Ready to play':[100,'Verified and added to your library.','']
 }[s]
 show(`<small>Request · ${titles[i][0]}</small><h2>${s}</h2>${bar(p)}<p role="status">${desc}</p><details><summary>Transfer details</summary><p>qBittorrent · #M0${i} · ${j.k?'4K · 8.4 GB':'1080p · 2.1 GB'}<br>${j.src}</p></details><div class="actions">${label?b(label,'advance('+i+')','primary')+b('Cancel request','cancelJob('+i+')'):action(i)+b('Library',"go('Library')")}</div>`)
}
function cancelJob(i){delete jobs[i];modal.close();refresh();restoreOrigin()}
function add(){show('<small>Fixture only · No network</small><h2>Add feed</h2><p>Try https://demo.invalid/rss or enter “broken” to see an error. Use sample addresses only.</p><input id="url" aria-label="Sample feed URL" placeholder="https://demo.invalid/rss" oninput="resetTest()"><p id="feedback" role="status"></p>'+b('Test feed','check()')+' <span id="save"></span>');modal.querySelector('input').focus()}
function resetTest(){for(const id of ['feedback','save'])document.getElementById(id).textContent=''}
function check(){
 resetTest()
 const ok=/^https:\/\/[a-z0-9-]+\.invalid\/rss$/i.test(document.querySelector('#url').value)
 document.querySelector('#feedback').textContent=ok?'Valid sample RSS · 0 items':'Test failed. Use an HTTPS .invalid address ending in /rss.'
 if(ok)document.querySelector('#save').innerHTML=b('Save feed','saveFeed()','primary')
}
function saveFeed(){const name=new URL(document.querySelector('#url').value).hostname;if(feeds.some(f=>f.name===name)){document.querySelector('#feedback').textContent='Already added.';return}feeds.push({id:next++,name,on:true});modal.close();render();restoreOrigin()}
function testFeed(id){show('<small>Simulated test</small><h2>Feed reachable</h2><p>Valid RSS · '+(id<2?'3':'0')+' titles. No settings changed.</p>')}
function toggle(id){const f=feeds.find(f=>f.id===id);f.on=!f.on;refresh()}
function removeFeed(id){show('<h2>Remove feed?</h2><p>Existing requests and library items will stay.</p>'+b('Remove feed','removeNow('+id+')'))}
function removeNow(id){feeds=feeds.filter(f=>f.id!==id);modal.close();render();restoreOrigin()}
function play(i){
 current=i;times[i]=times[i]||0
 show(art(i,true)+'<div id="subs"></div><section class="controls"><small>'+ep(i)+titles[i][0]+' · Simulated playback</small><p id="time"></p><div id="progress"></div><div class="actions">'+b('Pause','pause()','primary')+b('−10s','seek(-10)')+b('+10s','seek(10)')+b('Subtitles','captions()','cc')+'</div></section>',()=>{refresh();detail(i)},true)
 playing=true;update()
}
function pause(){playing=!playing;update()}
function captions(){tracks[current]=!tracks[current];update()}
function seek(n){times[current]=Math.max(0,Math.min(total(current),times[current]+n));if(times[current]===total(current)){times[current]=0;leave();return}update()}
function update(){
 const i=current,t=times[i]
 modal.querySelector('.primary').textContent=playing?'Pause':'Play'
 modal.querySelector('.cc').textContent='Subtitles · '+(tracks[i]?'English':'Off')
 document.querySelector('#subs').textContent=tracks[i]?['Did you see it?','There, just beyond the horizon.','Wait for the light.'][Math.floor(t/4)%3]:''
 document.querySelector('#time').textContent=clock(t)+' / '+clock(total(i))
 document.querySelector('#progress').innerHTML=bar(100*t/total(i))
}
setInterval(()=>{if(playing&&modal.open)seek(1)},1000)
function guide(){show('<small>Reelbell · Rehearsal</small><h2>From poster to play</h2><p>1. Open Red Interval. Choose 1080p to see two sources share a release.</p><p>2. Start the transfer, simulate an interruption and retry. Open Transfer details to check the ID.</p><p>3. Finish, verify and play. Turn on subtitles, skip ahead and go back to resume.</p><p>4. Visit Feeds to test a sample address. Reload to reset everything.</p>'+b('Open Red Interval','detail(2)','primary'))}
document.addEventListener('keydown',e=>{
 const key=e.key,el=document.activeElement
 if(key==='Escape'&&!modal.open){go('Home');return}
 if(!key.startsWith('Arrow')||el.matches('input')&&['ArrowLeft','ArrowRight'].includes(key))return
 e.preventDefault()
 const items=[...(modal.open?modal:document).querySelectorAll('button,input,summary')].filter(x=>x.offsetWidth)
 if(!items.includes(el)){(document.querySelector('nav .active')||items[0])?.focus();return}
 const center=x=>{const r=x.getBoundingClientRect();return [r.x+r.width/2,r.y+r.height/2]}
 const [x,y]=center(el),vert=/Down|Up/.test(key),sign=/Up|Left/.test(key)?-1:1
 if(!vert&&el.closest(".actions,nav")){const next=sign>0?el.nextElementSibling:el.previousElementSibling;if(next?.matches("button")){next.focus();return}}
 let best=Infinity,target
 for(const item of items){
 const [a,c]=center(item),forward=sign*(vert?c-y:a-x),cross=Math.abs(vert?a-x:c-y)
 if(forward>4&&forward+cross*2<best){best=forward+cross*2;target=item}
 }
 target?.focus()
})
render()
