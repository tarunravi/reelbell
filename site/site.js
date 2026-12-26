'use strict'
const platforms=[...document.querySelectorAll('nav button')]
const frames=document.querySelectorAll('.film img')
const dialog=document.querySelector('dialog')
const input=document.querySelector('#origin')
let active=0
function select(i){
  active=(i+platforms.length)%platforms.length
  platforms.forEach((button,index)=>{
    button.setAttribute('aria-pressed',index===active)
    document.getElementById(button.getAttribute('aria-controls')).hidden=index!==active
    frames[index].classList.toggle('current',index===active)
  })
  document.querySelector('.paging b').textContent=String(active+1).padStart(2,'0')
}
platforms.forEach((button,i)=>button.onclick=()=>select(i))
document.querySelectorAll('.paging button').forEach((b,i)=>b.onclick=()=>select(active+(i?1:-1)))
document.addEventListener('keydown',event=>{
  if(dialog.open || event.altKey || event.metaKey || event.ctrlKey)return
  if(event.key==='ArrowRight'||event.key==='ArrowLeft'){
    select(active+(event.key==='ArrowRight'?1:-1))
    if(event.target.closest('nav'))platforms[active].focus()
  }
})
document.querySelector('.setup').onclick=()=>{dialog.showModal();input.select()}
document.querySelector('.close').onclick=()=>dialog.close()
input.oninput=()=>input.setCustomValidity('')
document.querySelector('form').onsubmit=event=>{
  event.preventDefault()
  try{
    const address=new URL(input.value)
    if(!['localhost','127.0.0.1','cuehouse.localhost','[::1]'].includes(address.hostname)||
      !['http:','https:'].includes(address.protocol)||address.username||address.password||
      address.pathname!=='/'||address.search||address.hash||address.port==='0')throw Error()
    location.assign(address.origin+'/')
  }catch{
    input.setCustomValidity('Use a local server address like http://127.0.0.1:19248 without a path or login.')
    input.reportValidity()
  }
}
