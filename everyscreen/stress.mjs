import {chromium} from 'playwright-core'
import fs from 'node:fs'
import {setTimeout as sleep} from 'node:timers/promises'
import {execSync} from 'node:child_process'
const hz=Number(execSync('getconf CLK_TCK'))
const read=p=>{try{return fs.readFileSync(p,'utf8')}catch{return ''}}
const base='http://127.0.0.1:3111'
await (await fetch(base+'/load')).text()
import {devServerPid} from './dev-process.mjs'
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
const html=read('public/everyscreen.html')
for(const mode of process.argv.length>2?process.argv.slice(2):['independent','sync','visible']){
 const record=process.env.RECORD!=='0'
 const events=process.env.RECORD==='changes'
 const dir=(process.env.RESULTS||'capture')+'/'+mode
 fs.mkdirSync(dir,{recursive:true})
 const host=await chromium.launchServer({executablePath:process.env.CHROME||'/usr/bin/chromium'})
 const browser=await chromium.connect(host.wsEndpoint())
 try{
 const page=await browser.newPage({viewport:{width:1280,height:800}})
 const cdp=await browser.newBrowserCDPSession()
 console.log((await cdp.send('SystemInfo.getInfo')).gpu.devices[0].deviceString)
 page.on('pageerror',e=>console.log(e.message.slice(0,120)))
 const all=mode==='independent'
 const data=all?html.split('let cleanup=')[0]+`
 status.value="Loading first 10"
 live.src='/load'
 while(presets.length){
   const group=presets.splice(0,frames.length===1?9:10).map(dims=>create(dims,true))
   for(const f of group) f.src='/load'
   resize()
   while(!group.every(f=>f.contentDocument?.querySelector('main')?.dataset.step==='0'))
     await new Promise(resolve=>setTimeout(resolve,150))
   status.value=frames.length+' independent'
 }
 resize()</script>`:html
 // Serve the test shell via CDP without disabling the asset cache.
 const client=await page.context().newCDPSession(page)
 await client.send('Fetch.enable',{patterns:[{urlPattern:'*/everyscreen.html*'}]})
 client.on('Fetch.requestPaused',e=>client.send('Fetch.fulfillRequest',{requestId:e.requestId,responseCode:200,responseHeaders:[{name:'Content-Type',value:'text/html; charset=utf-8'}],body:Buffer.from(data).toString('base64')}))
 const take=()=>sample(host.process().pid)
 const log={record,events,start:take(),shots:[],steps:[]}
 const samples=[]
 const timer=setInterval(()=>samples.push(sample(host.process().pid,false)),500)
 timer.unref()
 let done=false
 async function capture(){
  while(!done){
   const file=log.shots.length+'.jpg'
   await page.screenshot({path:dir+'/'+file,quality:84,timeout:360000})
   const s=take()
   log.shots.push({...s,file})
   await sleep(log.ready?350:900)
  }
 }
 await page.goto(base+'/everyscreen.html?path=/load&count=100&zoom=40%25&mode='+mode,{waitUntil:'commit'})
 const recording=record&&!events?capture():Promise.resolve()
 async function changed(){
   if(!events)return
   // Capture one composed frame per verified state instead of polling static content.
   await page.evaluate(()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(()=>resolve()))))
   const file=log.shots.length+'.jpg'
   const {data}=await client.send('Page.captureScreenshot',{format:'jpeg',quality:84})
   fs.writeFileSync(dir+'/'+file, Buffer.from(data,'base64'))
   log.shots.push({...take(),file})
 }
 async function verify(n){
   await page.waitForFunction(([n,virtual])=>{
     const frames=[...document.querySelectorAll('iframe')]
     return (virtual?frames.length>1:frames.length===100)&&frames.every(f=>{
       const d=f.contentDocument
       return d?.querySelector('main')?.dataset.step===String(n)&&d.querySelectorAll('svg polyline').length===60&&d.querySelector('button').textContent==='Cycle '+n+' →'
     })
   },[n,mode==='visible'],{timeout:420000,polling:150})
 }
 await verify(0)
 log.ready=take()
 console.log(mode,'ready',(log.ready.time-log.start.time)/1000,log.ready.ram)
 await changed()
 await sleep(1600)
 log.before=take()
 for(let n=1;n<=6;n++){
   const start=performance.now()
   await page.evaluate(all=>{
     const frames=[...document.querySelectorAll('iframe')]
     for(const f of all?frames:[frames[1]])f.contentDocument.querySelector('button').click()
   },all)
   await verify(n)
   log.steps.push({ms:performance.now()-start,...take()})
   const end=performance.now()
   await changed()
   await sleep(Math.max(0,900-(performance.now()-end)))
 }
 log.after=take()
 await page.evaluate(()=>window.scrollTo(0,document.body.scrollHeight))
 await sleep(1800)
 await verify(6)
 clearInterval(timer)
 log.samples=samples
 await page.locator('iframe').last().waitFor({state:'visible'})
 if(mode!=='visible')await page.waitForFunction(()=>document.querySelector('iframe:last-of-type') && [...document.querySelectorAll('iframe')].at(-1).contentWindow.innerWidth===2568)
 await changed()
 log.mounted=await page.locator('iframe').count()
 done=true
 await recording
 fs.writeFileSync(dir+'/log.json',JSON.stringify(log,null,2))
 for(const [a,b] of [[log.start,log.ready],[log.before,log.after]]){
   const seconds=(b.time-a.time)/1000
   const cpu=b.browser+b.next-a.browser-a.next
   console.log({seconds,cpu,share:cpu*50/seconds})
 }
 console.log(mode,log.mounted,log.steps.map(s=>Math.round(s.ms)),log.shots.length)
 }finally{await host.close()}
}
