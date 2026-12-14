import {spawn} from 'node:child_process'
import {mkdtempSync,cpSync,readdirSync,writeFileSync,mkdirSync,createWriteStream} from 'node:fs'
import {resolve,dirname,join} from 'node:path'
import {createRequire} from 'node:module'
import {once} from 'node:events'
const [name,project,bundler='webpack',mode='eco']=process.argv.slice(2)
const fixture=resolve(project)
const root=mkdtempSync(join(dirname(fixture),'cold-'))
for(const f of readdirSync(fixture))if(!['.next','node_modules','.git'].includes(f))cpSync(join(fixture,f),join(root,f),{recursive:true})
const next=createRequire(resolve(root,'package.json')).resolve('next/dist/bin/next')
const port='3177'
const target='http://127.0.0.1:'+port+'/'
const dest='timing/startup/'+name
mkdirSync(dest,{recursive:true})
const log=createWriteStream(dest+'/server.log')
const mark=()=>Math.round(performance.now()-start)
const start=performance.now()
const child=spawn(process.execPath,[next,'dev','--'+bundler,'-H','127.0.0.1','-p',port],{cwd:root,env:{...process.env,NEXT_TELEMETRY_DISABLED:'1'}})
child.stdout.pipe(log,{end:false})
child.stderr.pipe(log,{end:false})
const stats={name,bundler,mode}
const ready=new Promise((ok,fail)=>{
 child.on('exit',code=>fail(Error('Next exited '+code)))
 let output=''
 child.stdout.on('data',data=>{
   output+=data
   if(output.includes('Ready in') && !stats.server){stats.server=mark();ok()}
 })
})
async function run(label){
 const {launch,attach}=await import('./lib/viewer.mjs')
 const from=label==='cold'?0:mark()
 const ms=()=>mark()-from
 const browser=await launch(true)
 try{
 const page=await browser.newPage({viewport:{width:1660,height:1080}})
 const row=stats[label]={}
 page.on('pageerror',err=>console.log(err.message.slice(0,120)))
 page.on('response',response=>{
   if(response.url()===target)row.headers=ms()
 })
 row.browser=ms()
 if(!from)await ready
 row.attach=ms()
 await attach(page,target,{mode})
 page.setDefaultTimeout(75000)
 await page.waitForFunction(()=>document.querySelector('iframe')?.contentDocument?.querySelector('[aria-label=Count]')?.textContent==='0')
 row.firstDOM=ms()
 const button=page.locator('iframe').first().contentFrame().locator('[aria-label="Increment value"]')
 await button.click()
 await page.waitForFunction(()=>document.querySelector('iframe')?.contentDocument?.querySelector('[aria-label=Count]')?.textContent==='1')
 row.firstClick=ms()
 await page.waitForFunction(()=>{
   const frames=[...document.querySelectorAll('iframe')]
   return frames.length===100 && frames.every(f=>f.contentDocument.querySelector('[aria-label=Count]')?.textContent==='1')
 })
 await page.evaluate(()=>new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(()=>r()))))
 row.all=ms()
 row.navigation=await page.evaluate(()=>{
   const w=document.querySelector('iframe').contentWindow
   const {responseStart,responseEnd,domContentLoadedEventEnd,loadEventEnd}=w.performance.getEntriesByType('navigation')[0]
   return {responseStart,responseEnd,domContentLoadedEventEnd,loadEventEnd}
 })
 console.log(label,row)
 writeFileSync(dest+'/timings.json',JSON.stringify(stats,null,2))
 }finally{await browser.close()}
}
try{
 await run('cold')
 await run('reopen')
}finally{
 child.kill('SIGTERM')
 if(child.exitCode===null&&!child.signalCode)await once(child,'exit')
 log.end()
}
