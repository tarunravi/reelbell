'use strict'
const bookIndexes={all:'All catalogs',librivox:'LibriVox',archive:'Archive · Books & Poetry'}
function bookIndex(){
  for(const name of state.bookCatalogs||[])if(/^[a-z][a-z0-9_-]{1,30}$/.test(name))bookIndexes[name]=name
  return '<select aria-label="Audiobook index" data-books-index>'+Object.entries(bookIndexes).map(([key,label])=>
    '<option value="'+key+'" '+(key===localStorage.bookIndex?'selected':'')+'>'+label+'</option>').join('')+'</select>'
}
function preferences(){
  return `<div class="prefs"><h2>Home charts</h2><p>AniList ranks anime. Cinemeta ranks TV and movies. Cuehouse combines daily positions over 7 or 30 days and boosts matches in your feeds.</p>
    <div class="actions">${Object.entries(charts).map(([k,v])=>`<label><input type="checkbox" data-chart="${k}" ${chartEnabled(k)?'checked':''}> ${v}</label>`).join('')}</div>
    <h2>Audiobooks</h2><p>Choose the default catalog on this device.</p>
    <div class="actions">${bookIndex()} <a class="button" href="#books">Open audiobooks →</a></div></div>`
}
const chartEnabled=k=>localStorage['chart.'+k]!=='off'
document.addEventListener('change',({target:t})=>{
  if(t.matches('[data-books-index]'))localStorage.bookIndex=t.value
  if(t.dataset.chart)localStorage['chart.'+t.dataset.chart]=t.checked?'on':'off'
})
function books(){
  return `<section id="books"><small>Library / Audio</small><h1>Audiobooks</h1>
    <form class="actions"><input type="search" aria-label="Title or author" placeholder="Title or author" required minlength="2" maxlength="120">
    ${bookIndex()}<button class="primary">Search</button></form>
    <p role="status"></p><div class="reader"></div><div class="hits"></div><div class="saved"></div></section>`
}
async function initBooks(){
  const root=$('#books'), get=s=>root.querySelector(s), form=get('form'), status=get('[role=status]'), panel=get('.reader')
  let saved=[],request=0
  const issue=e=>status.textContent=e.message
  function rows(target,label,list){
    const box=get(target)
    box.innerHTML='<h2>'+label+'</h2>'+list.map(b=>`<button class="book-row"><strong>${esc(b.title)}</strong><span>${esc(b.author)}${b.catalog?' · '+esc(bookIndexes[b.catalog]):''}${b.downloaded?' · Downloaded':''}</span></button>`).join('')
    box.querySelectorAll('button').forEach((btn,i)=>btn.onclick=()=>openBook(list[i]))
  }
  async function shelf(){
    saved=(await api('books')).saved
    rows('.saved','My audiobooks',saved)
    if(!saved.length)get('.saved').insertAdjacentHTML('beforeend','<p>Search for a book to start your collection.</p>')
  }
  form.onsubmit=async e=>{
    e.preventDefault();e.stopPropagation()
    const btn=get('form button')
    btn.disabled=true
    status.textContent='Searching…'
    try{
      const list=await api('books?'+new URLSearchParams({q:get('input').value.trim(),index:get('select').value}))
      rows('.hits','Results',list)
      status.textContent=list.length?'':'No matches. Try another title or catalog.'
    }catch(e){issue(e)}finally{btn.disabled=false}
  }
  async function openBook(row){
    const n=++request
    status.textContent='Loading chapters…'
    try{
      const b=row.chapters?row:await api('books?id='+encodeURIComponent(row.id))
      if(n!==request||!root.isConnected)return
      get('audio')?.dispose?.();get('audio')?.pause()
      status.textContent=''
      panel.innerHTML=`<div class="record"><div class="disc" aria-hidden="true"></div><div><h2>${esc(b.title)}</h2><p>${esc(b.author)}</p><button class="save"></button></div></div>
        <canvas aria-hidden="true"></canvas>
        <h3></h3><audio controls preload="none"></audio><div class="actions">
        <button class="prev">Previous</button><button class="next">Next</button>
        <select aria-label="Speed" class="rate">${[.75,1,1.25,1.5,1.75,2].map(v=>`<option value="${v}" ${v===1?'selected':''}>${v}×</option>`).join('')}</select>
        <a class="button" download>Download chapter</a></div>
        <div class="chapters">${b.chapters.map((c,i)=>`<button class="book-row">${i+1}. ${esc(c.title)}</button>`).join('')}</div>`
      const save=get('.save'), audio=get('audio'), key='listen.'+b.id
      listenMeter(audio,get('canvas'))
      let added=saved.some(r=>r.id===b.id), index=0
      const label=()=>save.textContent=added?'Remove from library':'+ Add to library'
      label()
      save.onclick=async()=>{
        save.disabled=true
        try{await api('book_save',{id:b.id,saved:!added});added=!added;label();await shelf()}
        catch(e){issue(e)}finally{save.disabled=false}
      }
      const buttons=panel.querySelectorAll('.chapters button')
      function play(i,seconds=0,start=true){
        if(!b.chapters[i])return
        index=i
        const c=b.chapters[i]
        get('h3').textContent=c.title
        get('.prev').disabled=i===0
        get('.next').disabled=i===buttons.length-1
        buttons.forEach((btn,j)=>btn.setAttribute('aria-current',String(j===i)))
        audio.src=get('[download]').href='/listen/'+b.id+'/'+c.id+'.mp3'
        audio.onloadedmetadata=()=>{audio.currentTime=seconds;audio.playbackRate=Number(get('.rate').value)}
        if(start)audio.play().catch(issue)
      }
      buttons.forEach((btn,i)=>btn.onclick=()=>play(i))
      get('.prev').onclick=()=>play(index-1)
      get('.next').onclick=()=>play(index+1)
      get('.rate').onchange=e=>audio.playbackRate=Number(e.target.value)
      audio.onended=()=>play(index+1)
      audio.onerror=()=>status.textContent='Chapter unavailable. Try another edition or check the server connection.'
      audio.ontimeupdate=()=>{if(audio.currentTime>0)localStorage[key]=JSON.stringify([index,Math.floor(audio.currentTime)])}
      play(...JSON.parse(localStorage[key]||'[0,0]'),false)
      panel.scrollIntoView({block:'nearest'})
    }catch(e){issue(e)}
  }
  await shelf()
}
if(navigator.userAgent.includes('CuehouseNative'))document.documentElement.classList.add('native')

// The dots show recent playback levels. Keep the native audio element usable
// on devices without Web Audio and when the listener prefers reduced motion.
function listenMeter(audio,canvas){
  const ctx=canvas.getContext('2d')
  const levels=Array(81).fill(0)
  let context, analyser, frame, samples
  function draw(){
    const w=canvas.width=Math.max(200,canvas.clientWidth*2)
    canvas.height=136
    if(analyser&&!audio.paused){
      analyser.getByteTimeDomainData(samples)
      const power=samples.reduce((sum,x)=>sum+(x-128)**2,0)/samples.length
      levels.shift()
      levels.push(Math.min(7,Math.round(Math.sqrt(power)/4)))
    }
    levels.forEach((level,i)=>{
      ctx.fillStyle=level?'#abede6':'#677681'
      for(let j=-level;j<=level;j++){
        ctx.beginPath()
        ctx.arc((i+.5)*w/levels.length,68+j*8,Math.min(3,w/230),0,Math.PI*2)
        ctx.fill()
      }
    })
    if(analyser&&!audio.paused&&audio.isConnected)frame=requestAnimationFrame(draw)
  }
  draw()
  if(!window.AudioContext||matchMedia('(prefers-reduced-motion: reduce)').matches)return
  audio.onplaying=async()=>{
    try{
      if(!context){
        context=new AudioContext()
        await context.resume()
        if(context.state!=='running'||!audio.isConnected)return
        analyser=context.createAnalyser()
        analyser.fftSize=512
        samples=new Uint8Array(analyser.fftSize)
        context.createMediaElementSource(audio).connect(analyser).connect(context.destination)
      }
      if(context.state==='suspended')await context.resume()
      cancelAnimationFrame(frame)
      draw()
    }catch{context?.close()}
  }
  audio.dispose=()=>{audio.pause();cancelAnimationFrame(frame);context?.close()}
}
