'use strict'

// WebKit's native MP4 loader expects byte ranges. FFmpeg's live output has no
// final size, so feed its fragmented H.264/AAC into a bounded MediaSource.
function attachFragments(element, path, audio, duration, signal, failed){
  const MSE=window.MediaSource || window.ManagedMediaSource
  const type='video/mp4; codecs="avc1.640028'+(audio?',mp4a.40.2':'')+'"'
  if(!MSE?.isTypeSupported(type))return false
  const media=new MSE()
  const url=URL.createObjectURL(media)
  const network=new AbortController()
  element.addEventListener('error',()=>network.abort(),{once:true,signal})
  signal.addEventListener('abort',()=>{
    network.abort()
    URL.revokeObjectURL(url)
  },{once:true})
  if(MSE===window.ManagedMediaSource)element.disableRemotePlayback=true
  media.addEventListener('sourceopen',async()=>{
    let reader
    try{
      const buffer=media.addSourceBuffer(type)
      media.duration=duration
      function update(operation){
        return new Promise((resolve,reject)=>{
          const done=event=>{
            buffer.removeEventListener('updateend',done)
            buffer.removeEventListener('error',done)
            signal.removeEventListener('abort',done)
            if(event.type==='updateend')resolve()
            else reject(Error('Buffer update interrupted'))
          }
          buffer.addEventListener('updateend',done)
          buffer.addEventListener('error',done)
          signal.addEventListener('abort',done)
          try{operation()}catch{done({type:'error'})}
        })
      }
      const response=await fetch(path,{signal:network.signal})
      if(!response.ok||!response.body)throw Error('Stream unavailable')
      reader=response.body.getReader()
      while(!network.signal.aborted && media.readyState==='open'){
        const ranges=buffer.buffered
        if(ranges.length && ranges.start(0)<element.currentTime-24){
          await update(()=>buffer.remove(0,element.currentTime-12))
          continue
        }
        if(ranges.length && ranges.end(ranges.length-1)>element.currentTime+22){
          await new Promise(resolve=>setTimeout(resolve,300))
          continue
        }
        const part=await reader.read()
        if(signal.aborted)return
        if(part.done){media.endOfStream();return}
        await update(()=>buffer.appendBuffer(part.value))
      }
    }catch{
      if(!signal.aborted)failed()
    }finally{
      network.abort()
      if(reader)reader.cancel().catch(()=>{})
    }
  },{once:true,signal})
  element.src=url
  return true
}
