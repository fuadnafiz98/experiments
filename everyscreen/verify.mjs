#!/usr/bin/env node
// Exercise a real local project without copying the viewer to its public folder.
import fs from 'node:fs'
import {basename} from 'node:path'
import {localURL,prepare} from './lib/routes.mjs'
import {launch,attach} from './lib/viewer.mjs'
if(process.argv.length<3)throw Error('Usage: node verify.mjs cases/my-app.json')
for(const file of process.argv.slice(2)){
 const {url,steps,warm=[]}=JSON.parse(fs.readFileSync(file))
 const folder='timing/'+basename(file,'.json')
 fs.mkdirSync(folder,{recursive:true})
 const prep=await prepare(localURL(url).origin,warm)
 if(prep.errors.length)throw Error(prep.errors.join(', '))
 console.log(file,prep)
 const browser=await launch(true)
 const page=await browser.newPage({viewport:{width:1660,height:1080}})
 page.setDefaultTimeout(45000)
 page.on('pageerror',err=>console.error(err.message.slice(0,200)))
 const log=[]
 try{
   const opened=performance.now()
   await attach(page,url)
   for(const [i,step] of steps.entries()){
     const card=page.locator('article').nth(step.card||0)
     await card.evaluate(e=>e.scrollIntoView({block:'center'}))
     const iframe=card.locator('iframe')
     await iframe.waitFor()
     const size=await iframe.getAttribute('title')
     const button=step.click&&card.frameLocator('iframe').locator(step.click).first()
     if(button)await button.waitFor()
     const prior=await page.evaluate(()=>window.mirrorTime||0)
     const start=i?performance.now():opened
     if(button)await button.click()
     const dispatched=Math.round(performance.now()-start)
     await page.waitForFunction(({path,expect,text})=>{
       const frames=[...document.querySelectorAll('iframe')]
       return frames.length===100 && frames[0].contentWindow.location.pathname===path &&
         frames.every(f=>f.contentDocument?.querySelector(expect)?.textContent.trim()===text)
     },step)
     const domMs=Math.round(performance.now()-start)
     await page.evaluate(()=>new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(()=>r()))))
     const ms=Math.ceil(performance.now()-start)
     const routeChange=i>0 && step.path!==log[i-1].path
     const mirrorMs=Math.round(await page.evaluate(()=>window.mirrorTime||0)-prior)
     console.log(i,size,step.path,step.text,ms+'ms',{mirrorMs,dispatched,domMs})
     if(i&&ms>=3000)process.exitCode=1
     await page.screenshot({path:folder+'/'+i+'.jpg',quality:90,caret:'initial'})
     log.push({...step,ms,size,routeChange,mirrorMs,dispatched,domMs})
     fs.writeFileSync(folder+'/log.json',JSON.stringify({prep,log},null,2))
   }
 }catch(e){
   await page.screenshot({path:folder+'/failure.jpg'})
   throw e
 }finally{await browser.close()}
}
