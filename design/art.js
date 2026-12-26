// Original screen prints. Deterministic texture and silhouettes, no image requests.
let printNumber=0
function printArt(i,wide=false){
 const gradient=++printNumber
 let seed=i+7
 const rand=()=> (seed=seed*16807%2147483647)/2147483647
 const repeat=(n,fn)=>Array.from({length:n},(_,k)=>fn(k)).join('')
 const path=(d,c)=>'<path d="'+d+'" fill="'+c+'"/>'
 const circle=(x,y,r,c)=>'<circle cx="'+x+'" cy="'+y+'" r="'+r+'" fill="'+c+'"/>'
 const rect=(x,y,w,h,c)=>'<rect x="'+x+'" y="'+y+'" width="'+w+'" height="'+h+'" fill="'+c+'"/>'
 const [sky,haze,sun,far,land,ink]=[
 ['#394964','#f69568','#ffedb0','#a45a52','#463748','#141927'],
 ['#142c43','#70bdb1','#e8fbc0','#548b85','#25485a','#091c29'],
 ['#cf3839','#ff9b55','#ffcc7b','#a33438','#5b223a','#220f21'],
 ['#565788','#d6a9aa','#f8ddcd','#685b87','#35315a','#19162b'],
 ['#8d4029','#ffbf64','#fff2bf','#d97539','#98412b','#361e21'],
 ['#142137','#4679af','#dad8f2','#365080','#1d3359','#0a142d'],
 ['#2e5c55','#c3cf83','#fff8c3','#769768','#37554b','#112827'],
 ['#84354e','#ec8a87','#ffdfac','#b95a61','#572741','#240f23']
 ][i]
 const ridge=(y,height,c)=>path('M0 610V'+y+repeat(81,k=>'L'+k*15+' '+(y-height*(.4+.24*Math.sin(k*.27+i)+.21*Math.sin(k*.53)+.18*rand())))+'V610Z',c)
 const pine=(x,y,h,c)=>path('M'+x+' '+(y-h)+'l'+h*.16+' '+h*.68+'h-'+h*.065+'l'+h*.14+' '+h*.32+'h-'+h*.47+'l'+h*.14+' -'+h*.32+'h-'+h*.065+'Z',c)
 let s=rect(0,0,1200,600,'url(#sky'+gradient+')')
 s+=repeat(90,()=>circle(rand()*1200,rand()*270,rand()*1.15,'#fff8'))
 s+=circle(i===0?811:885,i===5?242:255,i===5?119:97,sun)
 s+=repeat(18,()=>{let x=rand()*1200,y=130+rand()*210;return path('M'+x+' '+y+'l'+(60+rand()*200)+' -4 -58 6Z','#ffddbc42')})
 if([0,3,7].includes(i)){
  s+=ridge(375,94,far)+ridge(388,54,land)+rect(0,378,1200,222,far)
  s+=repeat(400,()=>rect(rand()*1200,378+rand()*222,rand()*85,rand()*3,rand()<.5?land:'#ffb78688'))
  s+=repeat(118,()=>rect((i?885:811)-80+rand()*122,378+rand()*182,rand()*71,rand()*3,sun))
  if(i===0){
   s+=path('M880 338L956 333 960 227H898Z','#ffe1b4')+path('M932 227H960L973 338H944Z',land)
   s+=path('M893 262H963L966 287H888Z','#bd4030')+rect(890,218,78,11,ink)+rect(903,183,52,35,ink)+rect(907,187,44,28,sun)+rect(927,184,4,34,ink)+path('M892 183L929 161 966 183Z',ink)+rect(928,141,2,28,ink)+rect(911,300,9,22,ink)
   s+=rect(966,301,84,43,'#ffe1b4')+path('M953 302L979 276H1041L1060 302Z','#a73627')+repeat(4,k=>rect(975+k*19,309,8,16,ink))
   s+=path('M1200 289L1099 315 1052 327 929 325 864 341 834 366 776 381 759 412 696 432 789 445 898 443 926 459 1050 468 1179 515H1200Z',ink)+path('M864 341L943 332 867 359 839 387 813 399 837 364Z',land)
   s+=repeat(16,k=>pine(1060+k*10,341,42+rand()*103,ink))
   s+=path('M673 410l19 -41v41Z M696 410v-30l13 30Z M664 413h55l-10 6h-36Z',ink)
  }else if(i===3){
   s+=path('M765 390L913 217V390Z M922 391V257L1007 391Z','#fff0d9')+path('M745 398H1031L994 424H793Z',ink)+rect(914,203,5,207,ink)
  }else s+=repeat(48,k=>{let x=610+k*12,h=40+rand()*150;return rect(x,390-h,13,h,ink)+repeat(6,j=>rect(x+3,394-h+j*7,4,3,sun))})
  s+=repeat(7,()=>{let x=660+rand()*153,y=153+rand()*120;return path('M'+x+' '+y+'q10 0 15 5q7 -8 16 -8q-10 3 -16 13Z',ink)})
 }else if(i===5){
  s+=circle(858,224,114,far)+repeat(14,k=>'<ellipse cx="885" cy="244" rx="'+(201+k*3)+'" ry="'+(27+k)+'" fill="none" stroke="'+sun+'" transform="rotate(-24 885 244)"/>')+ridge(520,150,land)
 }else{
  s+=ridge(435,206,far)+ridge(458,163,land)
  if(i===2)s+=repeat(9,k=>rect(694+k*47,185+k*21,24,380,ink))+path('M654 112L1120 330V355L654 143Z',ink)
  if(i===4)s+=path('M550 552Q907 317 1155 340L1200 600H550Z',far)+path('M606 580Q852 371 1200 418V600H600Z',land)
  if(i===1||i===6)s+=repeat(65,()=>pine(550+rand()*680,490,40+rand()*161,ink))
  if(i===6)s+=path('M736 475L899 293 1041 475Z',sun)+path('M899 293L957 475H865Z',far)
 }
 s+=ridge(606,122,ink)
 if(i===1||i===4||i===5)s+=circle(877,445,10,ink)+path('M866 456L889 456 898 505H887L886 545H876L874 504 868 545H860Z',ink)
 return '<svg aria-hidden="true" viewBox="'+(wide?'0 0 1200 600':'685 0 400 600')+'" preserveAspectRatio="xMaxYMid slice"><defs><linearGradient id="sky'+gradient+'" x2="0" y2="1"><stop stop-color="'+sky+'"/><stop offset=".64" stop-color="'+haze+'"/></linearGradient></defs>'+s+'</svg>'
}
