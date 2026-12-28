// A separate load generator for an explicitly configured, isolated canary.
// Requires a fresh test deployment and ordered, disposable fixture credentials.
import {readFileSync} from 'node:fs'
import {get} from 'node:https'
export function external(path,users,per){
  const read=p=>JSON.parse(readFileSync(p))
  const {url,metricsFile,certFile,enrollment,synthetic}=read(path)
  if(!synthetic||!/^wss:\/\/[^/]+$/.test(url))throw Error('need synthetic wss deployment')
  const ca=readFileSync(certFile),secret=readFileSync(metricsFile,'utf8').trim()
  const actors=read(enrollment)
  if(actors.length!==users||actors.some((a,i)=>a.user!=='u'+i||a.tenant!=='load'))throw Error('wrong load cohort')
  let peak=0
  async function stats(){
    const stats=await new Promise((resolve,reject)=>{
      const req=get('https'+url.slice(3)+'/metrics',{ca,headers:{Authorization:'Bearer '+secret}},r=>{
        let text=''
        r.on('data',d=>text+=d)
        r.on('end',()=>{
          try{if(r.statusCode!==200)throw Error('metrics refused');resolve(JSON.parse(text))}
          catch(e){reject(e)}
        })
      })
      req.on('error',reject);req.setTimeout(8000,()=>req.destroy())
    })
    peak=Math.max(stats.rss,peak)
    return {stats,peak,cpu:(stats.cpu.user+stats.cpu.system)/1e6,workerTicks:0}
  }
  return {url,ca,tokens:actors.map(a=>a.token),stats}
}
