import {readFileSync as read,writeFileSync} from 'node:fs'
process.chdir(import.meta.dirname)
const load=name=>read(name,'utf8')
const css=load('style.css').replace(/url\((fonts\/[^)]+)\)/g,(_,file)=>'url(data:font/woff2;base64,'+read(file).toString('base64')+')')
writeFileSync('index.html',`<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data:; font-src data:"><title>Reelbell · House programme</title><style>${css}</style><body><header></header><main></main><dialog></dialog><script>${load('art.js')}\n${load('app.js')}</script></body></html>`)
