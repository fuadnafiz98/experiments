import {prepare} from './lib/routes.mjs'
import {spawn} from 'node:child_process'
import {fileURLToPath} from 'node:url'
import {writeFileSync,rmSync} from 'node:fs'

// Only read-only demo GETs. One URL compiles a dynamic route without caching individual responses.
// Do not crawl arbitrary app links (even GET requests can have side effects).
const routes = ['/store','/store/item/1','/store/bag','/store/checkout',
                '/ops','/ops/feed','/ops/tickets/101','/ops/report','/','/details']
const started=performance.now()
const cli=fileURLToPath(import.meta.resolve('next/dist/bin/next'))
const child=spawn(process.execPath,[cli,'dev','--webpack','-H','127.0.0.1','-p','3111'],
                  {stdio:['inherit','pipe','inherit']})
const marker='.next/everyscreen-ready.json'
const elapsed=()=>Math.round(performance.now()-started)
let warming=false
let startupOutput=''
async function compile(){
 console.log('Everyscreen is preparing development routes…')
 const result=await prepare('http://127.0.0.1:3111',routes)
 const log={pid:child.pid,...result}
 // Keep Fast Refresh alive even when a route is being edited and fails to compile.
 if(log.errors.length)console.warn('Routes that did not prepare:',log.errors)
 log.startupMs=elapsed()
 writeFileSync(marker,JSON.stringify(log,null,2))
 console.log('Everyscreen ready in '+(log.startupMs/1000).toFixed(2)+'s — http://127.0.0.1:3111/everyscreen.html?count=100&mode=eco&path=/store')
}
child.stdout.on('data',data=>{
 process.stdout.write(data)
 if(warming)return
 startupOutput=(startupOutput+data.toString()).slice(-8192)
 if(startupOutput.includes('Ready in')){
   warming=true
   compile().catch(error=>{
     console.error('Development route preparation failed',error)
     process.exitCode=1
     child.kill()
   })
 }
})
for(const s of ['SIGINT','SIGTERM'])process.on(s,()=>child.kill(s))
child.on('exit',code=>{
 if(warming)rmSync(marker,{force:true})
 process.exitCode ||= code??0
})
