'use strict'

function versionLabel(label=''){
  return label.replace(/ · ([A-Z]{2}(?:\/[A-Z]{2})?)$/,(_,codes)=>' · '+codes.split('/').map(code=>streamLanguages[code.toLowerCase()]||code).join(' / '))
}

function isEnglishTrack(row){
  return /^eng?(?:[-_]|$)/i.test(row.language) || /^english\b/i.test(row.label)
}

function sourceHeight(row){
  return Number(/^(\d{3,4})p$/i.exec(row?.quality)?.[1])||0
}

// Do not silently change the dub when changing the resolution.
function playbackChoices(session,levels,measured){
  const {preferred,entry,info}=session
  const choices=new Map()
  if(!session.remote){
    for(const height of [1080,720,480,360]){
      if(height<info.height)choices.set(height,{transcode:true})
    }
    return choices
  }
  for(const row of preferred.alternatives?.()||[]){
    if(row===preferred.source&&levels)continue
    const height=sourceHeight(row)
    if(row.entry.kind==='Stream' && row.language===preferred.source?.language && height && !choices.has(height))
      choices.set(height,{row})
  }
  const height=sourceHeight(entry)||measured
  if(height && !levels?.length)choices.set(height,{row:preferred.source})
  // Prefer changing rendition within this stream over reconnecting.
  levels?.forEach(({height},level)=>{
    if(height>0)choices.set(height,{level})
  })
  return choices
}

// Last cue time can rule out an overlong cut. It cannot prove dialogue sync.
function preferredTiming(rows,duration){
  if(!duration)return 0
  return Math.max(0,rows.findIndex(row=>row.end>0 && row.end<=duration+2))
}

async function readSubtitleFile(file){
  if(file.size>2*1024*1024 || !/\.(srt|vtt)$/i.test(file.name))throw Error('Choose a .vtt or .srt file up to 2 MB.')
  let text=(await file.text()).replace(/^\uFEFF/,'').replace(/\r\n?/g,'\n').trim()
  if(!/^WEBVTT(?:\s|$)/.test(text)){
    text='WEBVTT\n\n'+text.replace(/(\d{2}:\d{2}:\d{2}),(\d{3})/g,'$1.$2')
  }
  if(!/\d\d:\d\d\.\d\d\d\s+-->\s+/.test(text))throw Error('No subtitle cues found in this file.')
  return {label:file.name,text:text+'\n',language:'und'}
}
