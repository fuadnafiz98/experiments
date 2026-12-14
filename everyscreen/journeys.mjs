import {chromium} from 'playwright-core'
import fs from 'node:fs'
import {devServerPid} from './dev-process.mjs'
import {execSync} from 'node:child_process'
const hz=Number(execSync('getconf CLK_TCK'))
const read=p=>{try{return fs.readFileSync(p,'utf8')}catch{return ''}}
const base='http://127.0.0.1:3111'
const server=devServerPid()
function sample(pid,memory=true){
 const rows=new Map()
 for(const id of fs.readdirSync('/proc').filter(i=>/^\d+$/.test(i))){
  const s=read('/proc/'+id+'/stat').split(') ').pop().split(' ')
  rows.set(id,{parent:s[1],cpu:(+s[11]+ +s[12])/hz})
 }
 const out={time:performance.now(),browser:0,next:0,gpu:0,ram:0,serverRam:0}
 for(const [id,row] of rows){
   let p=id
   while(p && p!==String(pid)&&p!==server)p=rows.get(p)?.parent
   if(!p)continue
   const ram=memory&&Number(read('/proc/'+id+'/smaps_rollup').match(/^Pss:\s+(\d+)/m)?.[1]||0)/1024
   out[p===server?'serverRam':'ram']+=ram
   out[p===server?'next':'browser']+=row.cpu
   if(read('/proc/'+id+'/cmdline').includes('--type=gpu-process'))out.gpu+=row.cpu
 }
 return out
}
const journeys={
 store:[
 [0,null,'/store','Studio prints','Arc / 01'],
 [1,'a[href="/store/item/1"]','/store/item/1','Arc / 01','Add to bag'],
 [25,'button','/store/item/1','Arc / 01','Bag (1)'],
 [41,'a[href="/store/bag"]','/store/bag','Your bag','Total $30'],
 [2,'a[href="/store"]','/store','Studio prints','Bag (1)'],
 [31,'a[href="/store/item/2"]','/store/item/2','Sol / 02','Bag (1)'],
 [0,'button','/store/item/2','Sol / 02','Bag (2)'],
 [99,'a[href="/store/bag"]','/store/bag','Your bag','Total $65'],
 [24,'button','/store/bag','Your bag','Total $35'],
 [3,'a.buy','/store/checkout','Checkout','Studio pickup · $35'],
 [37,'button','/store/checkout','Order preview','No payment taken'],
 [0,'a[href="/store"]','/store','Studio prints','Bag (0)']
 ],
 ops:[
 [0,null,'/ops','Inbox','90 requests'],
 [2,'button','/ops','Inbox','23 requests'],
 [26,'a[href="/ops/tickets/105"]','/ops/tickets/105','Missing receipt','#105'],
 [44,'button','/ops/tickets/105','Missing receipt','Assigned to me'],
 [1,'a[href="/ops/report"]','/ops/report','Weekly report','Urgent · 23'],
 [99,'a[href="/ops"]','/ops','Inbox','90 requests'],
 [0,'a[href="/ops/tickets/102"]','/ops/tickets/102','Billing sync','#102'],
 [27,'a[href="/ops"]','/ops','Inbox','90 requests']
 ]
}
const limit=3000
const overBudget=[]
const host=await chromium.launchServer({executablePath:process.env.CHROME||'/usr/bin/chromium'})
const browser=await chromium.connect(host.wsEndpoint())
const take=()=>sample(host.process().pid)
try{
for(const app of process.argv.length>2?process.argv.slice(2):Object.keys(journeys)){
 const page=await browser.newPage({viewport:{width:1660,height:1080}})
 page.setDefaultTimeout(45000)
 const dir=(process.env.JOURNEY_DIR||'journeys')+'/'+app
 fs.mkdirSync(dir,{recursive:true})
 const log=[]
 let requests=[]
 page.on('response',response=>{
   const req=response.request()
   const url=new URL(req.url())
   if(req.resourceType()==='fetch' && !url.pathname.startsWith('/_next/')||req.resourceType()==='document'){
     const timing=req.timing()
     requests.push({path:url.pathname,headersMs:Math.round(timing.responseStart),status:response.status()})
   }
 })
 page.on('pageerror',e=>console.error(e.message.slice(0,200)))
 try{
 const loadStart=performance.now()
 await page.goto(base+'/everyscreen.html?count=100&zoom=60%25&mode=eco&path=/'+app)
 for(const [i,[index,selector,path,title,state]] of journeys[app].entries()){
   const card=page.locator('article').nth(index)
   await card.evaluate(el=>el.scrollIntoView({block:'center'}))
   const f=card.locator('iframe')
   await f.waitFor({state:'visible'})
   const size=await f.getAttribute('title')
   const button=selector?card.frameLocator('iframe').locator(selector).first():null
   if(button)await button.waitFor()
   if(i)requests=[]
   const before=take()
   const start=i?before.time:loadStart
   if(button)await button.click()
   await page.waitForFunction(([path,title,state])=>{
     const live=document.querySelector('iframe')
     const main=live.contentDocument?.querySelector('main')
     return live.contentWindow.location.pathname===path &&
       main?.querySelector('h1')?.textContent===title && main.textContent.includes(state)
   },[path,title,state])
   const liveMs=Math.round(performance.now()-start)
   await page.waitForFunction(([path,title,state])=>{
    const frames=[...document.querySelectorAll('iframe')]
    return frames.length===100 && frames[0].contentWindow.location.pathname===path &&
     frames.every(f=>{
       const main=f.contentDocument?.querySelector('main')
       return main?.querySelector('h1')?.textContent===title && main.textContent.includes(state)
     })
   },[path,title,state])
   await page.waitForFunction(()=>{
     const frames=[...document.querySelectorAll('iframe')]
     return frames.every(f=>{
       const header=f.contentDocument.querySelector('main header')
       return header && f.contentWindow.getComputedStyle(header).display==='flex'
     })
   })
   // Include a rendering opportunity after all DOM and style assertions.
   await page.evaluate(()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(()=>resolve()))))
   const after=take()
   await page.waitForTimeout(300)
   const file=i+'.jpg'
   await page.screenshot({path:dir+'/'+file,quality:90,caret:'initial'})
   const ms=Math.ceil(after.time-start)
   const routeChange=i>0 && path!==log[i-1].path
   if(i && ms>=limit)overBudget.push({app,i,path,ms})
   console.log(app,i,path,ms+'ms', 'live observed',liveMs,'ms', requests)
   log.push({index,size,path,title,state,file,ms,routeChange,liveMs,requests,before,after})
   fs.writeFileSync(dir+'/log.json',JSON.stringify(log,null,2))
 }
 }catch(e){
   await page.screenshot({path:'/tmp/problem.jpg'})
   console.error(await page.evaluate(()=>[...document.querySelectorAll('iframe')].slice(0,2).map(f=>f.contentDocument.body.textContent.slice(0,200))))
   throw e
 }finally{await page.close()}
}
}finally{await host.close()}

if(overBudget.length){
 console.error('Development interactions at or above the 3000 ms limit',overBudget)
 process.exitCode=1
}
