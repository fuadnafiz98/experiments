import {createHash} from 'node:crypto'
import {readFileSync} from 'node:fs'
import {resolve,dirname} from 'node:path'
import {pathToFileURL} from 'node:url'
import {setTimeout as sleep} from 'node:timers/promises'

export function check(value,msg){if(!value)throw Error(msg)}
export function plan(path){
  const raw=JSON.parse(readFileSync(path))
  const p={batch:1,parallel:64,timeoutMs:5000,maxLagMs:500,connectPerSecond:200,...raw}
  const int=(v,limit)=>Number.isSafeInteger(v)&&v>=1&&v<=limit
  check(int(p.users,100000000)&&int(p.workers,Math.min(p.users,10000)),'invalid population')
  check(['http','socket','shared'].includes(p.mode),'invalid mode')
  check(int(p.parallel,8192)&&int(p.timeoutMs,120000)&&int(p.maxLagMs,60000)&&int(p.connectPerSecond,5000),'invalid limits')
  check(int(p.batch,512)&&(p.mode==='shared'||p.batch===1),'batch requires shared mode')
  check(p.workers<=Math.ceil(p.users/p.batch),'worker without a batch')
  if(p.mode==='shared')check(int(p.channels,1000)&&p.channels<=Math.floor(Math.ceil(p.users/p.batch)/p.workers),'invalid channels')
  check(Array.isArray(p.phases)&&p.phases.length>0&&p.phases.length<=100,'phases required')
  for(const a of p.phases){
    check(typeof a.name==='string'&&/^[a-zA-Z0-9_-]{1,32}$/.test(a.name)&&int(a.rounds,1000000)&&int(a.roundMs,86400000),'invalid phase')
  }
  if(p.maxScheduledP99Ms!==undefined)check(int(p.maxScheduledP99Ms,600000),'invalid latency gate')
  p.duration=p.phases.reduce((v,a)=>v+a.rounds*a.roundMs,0)
  check(p.duration<=7*86400000&&Number.isSafeInteger(p.users*p.phases.reduce((n,a)=>n+a.rounds,0)),'plan too long')
  const file=resolve(dirname(path),p.adapter)
  p.hash=createHash('sha256').update(JSON.stringify(p)).update(readFileSync(file)).digest('hex')
  p.adapter=pathToFileURL(file).href
  return p
}
export function partition(p,i){
  check(Number.isInteger(i)&&i>=0&&i<p.workers,'invalid worker')
  const at=n=>Math.min(p.users,Math.floor(Math.ceil(p.users/p.batch)*n/p.workers)*p.batch)
  const first=at(i),end=at(i+1),users=end-first
  return {i,first,end,users,channels:p.mode==='socket'?users:p.mode==='shared'?p.channels:0}
}
export function describe(p){
  const sockets=p.mode==='socket'?p.users:p.mode==='shared'?p.channels*p.workers:0
  return {hash:p.hash,users:p.users,workers:p.workers,sockets,mode:p.mode,usersPerMessage:p.batch,
    durationSeconds:p.duration/1000,maxOutstandingRequests:p.parallel*p.workers,
    phases:p.phases.map(a=>({...a,actions:p.users*a.rounds,actionsPerSecond:p.users*1000/a.roundMs}))}
}
function record(h,ms,n){
  const key=Math.max(0,Math.ceil(ms))
  h[key]=(h[key]??0)+n
}
export function quantile(h,p){
  let target=Object.values(h).reduce((a,b)=>a+b,0)*p
  if(!target)return null
  for(const [ms,n] of Object.entries(h))if((target-=n)<=0)return +ms
}
function counters(){
  return {planned:0,attempted:0,verified:0,invalid:0,timeouts:0,transportErrors:0,skipped:0,requests:0,latency:{},scheduledLatency:{},lag:{}}
}
const failures=['invalid','timeouts','transportErrors','skipped']
export async function execute(p,shard,driver,start,run){
  const {first,users,end}=shard
  const origin=performance.now()+start-Date.now()
  check(origin>=performance.now()-100,'missed scheduled start')
  const running=new Set(),busy=new Set(),seen=new Uint8Array(users)
  let peak=0,distinct=0,step=0,offset=0
  const stats=p.phases.map(()=>counters())
  const waitUntil=async time=>{
    let ms
    while((ms=time-performance.now())>=1)await sleep(Math.min(1000,Math.floor(ms)))
  }
  await waitUntil(origin)
  const cpu=process.cpuUsage()
  async function send(ctx,s,when,now){
    const n=ctx.count
    const cancel=new AbortController()
    let timer
    try{
      const deadline=new Promise((_,reject)=>{
        timer=setTimeout(()=>{cancel.abort();reject(Error('deadline'))},p.timeoutMs)
      })
      const ok=await Promise.race([driver.request(ctx,cancel.signal),deadline])
      if(ok!==true){s.invalid+=n;return}
      const then=performance.now()
      record(s.latency,then-now,n)
      record(s.scheduledLatency,then-when,n)
      s.verified+=n
      for(let j=ctx.first-first;j<ctx.first-first+n;j++)if(!seen[j]){seen[j]=1;distinct++}
    }catch{ s[cancel.signal.aborted?'timeouts':'transportErrors']+=n }
    finally{clearTimeout(timer);busy.delete(ctx.first)}
  }
  for(const [phase,a] of p.phases.entries()){
    const s=stats[phase]
    for(let round=0;round<a.rounds;round++,step++,offset+=a.roundMs){
      for(let u=first;u<end;u+=p.batch){
        const n=Math.min(end-u,p.batch),when=origin+offset+(u-first)*a.roundMs/users
        await waitUntil(when)
        const now=performance.now()
        s.planned+=n
        record(s.lag,now-when,n)
        if(now-when>p.maxLagMs||running.size>=p.parallel||busy.has(u)){
          s.skipped+=n
          continue
        }
        const ctx={first:u,count:n,name:a.name,round,phase,step,id:step+'-'+u}
        s.attempted+=n;s.requests++;busy.add(u)
        const job=send(ctx,s,when,now)
        running.add(job)
        peak=Math.max(peak,running.size)
        job.then(()=>running.delete(job))
      }
    }
  }
  await waitUntil(origin+p.duration)
  await Promise.all(running)
  const elapsedMs=Math.ceil(performance.now()-origin),usage=process.cpuUsage(cpu)
  return {hash:p.hash,run,start,shard,elapsedMs,stats,distinct,peak,
    workerPeakKiB:process.resourceUsage().maxRSS,workerCpuMs:(usage.user+usage.system)/1000,
    ...driver.metrics()}
}
export function merge(p,rows){
  check(rows.length===p.workers,'incomplete worker set')
  const indices=new Set()
  const combined=p.phases.map(()=>counters())
  for(const r of rows){
    const i=r.shard.i,shard=partition(p,i)
    check(!indices.has(i)&&JSON.stringify(shard)===JSON.stringify(r.shard),'duplicate or wrong shard')
    indices.add(i)
    check(r.hash===p.hash&&r.start===rows[0].start&&r.run===rows[0].run&&r.target===rows[0].target,'different run, plan, target or start')
    for(const k of ['closed','unexpected','opened','sent','received','distinct','workerPeakKiB','elapsedMs']){
      check(Number.isSafeInteger(r[k])&&r[k]>=0,'invalid resource counter')
    }
    check(r.opened===shard.channels&&Number.isFinite(r.workerCpuMs)&&r.workerCpuMs>=0,'wrong worker metrics')
    check(r.stats.length===p.phases.length&&r.distinct>=0&&r.distinct<=shard.users,'invalid worker result')
    for(const [j,s] of r.stats.entries()){
      check(s.planned===shard.users*p.phases[j].rounds&&s.attempted+s.skipped===s.planned&&
        s.verified+s.invalid+s.timeouts+s.transportErrors===s.attempted,'action count mismatch')
      const out=combined[j]
      for(const k of Object.keys(out)){
        if(typeof out[k]==='number'){
          check(Number.isSafeInteger(s[k])&&s[k]>=0,'invalid counter')
          out[k]+=s[k]
        }else{
          let count=0
          for(const [ms,n] of Object.entries(s[k])){
            check(Number.isSafeInteger(+ms)&&+ms>=0&&Number.isSafeInteger(n)&&n>=0,'invalid histogram')
            record(out[k],+ms,n);count+=n
          }
          check(count===(k==='lag'?s.planned:s.verified),'missing histogram samples')
        }
      }
    }
  }
  const sum=k=>rows.reduce((n,r)=>n+r[k],0)
  const phases=combined.map((s,i)=>{
    const {lag,latency,scheduledLatency,...counts}=s
    const percentiles=h=>[.5,.95,.99].map(q=>quantile(h,q))
    return {name:p.phases[i].name,...counts,latencyMs:percentiles(latency),scheduledMs:percentiles(scheduledLatency),lagMs:percentiles(lag)}
  })
  const errors=phases.reduce((v,s)=>v+failures.reduce((n,k)=>n+s[k],0),0)
  const sockets=describe(p).sockets
  const latencyGate=p.maxScheduledP99Ms===undefined||phases.every(s=>s.scheduledMs[2]!==null&&s.scheduledMs[2]<=p.maxScheduledP99Ms)
  return {passed:latencyGate&&errors===0&&sum('distinct')===p.users&&sum('closed')===0&&sum('unexpected')===0&&sum('opened')===sockets,
    ...(p.maxScheduledP99Ms?{maxScheduledP99Ms:p.maxScheduledP99Ms,latencyGate}:{}),run:rows[0].run,start:rows[0].start,hash:p.hash,workers:p.workers,users:p.users,verifiedUsers:sum('distinct'),
    openedWebSockets:sum('opened'),unexpectedCloses:sum('closed'),unexpectedReplies:sum('unexpected'),
    elapsedMs:Math.max(...rows.map(r=>r.elapsedMs)),workerCpuMs:Math.round(sum('workerCpuMs')),
    sumWorkerPeakMiB:+(sum('workerPeakKiB')/1024).toFixed(2),bytesSent:sum('sent'),bytesReceived:sum('received'),
    errors,phases}
}
