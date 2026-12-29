// The server and load generator run in separate processes, even on loopback.
import {external} from './remote.mjs'
import {fork,execFileSync} from 'node:child_process'
import {fileURLToPath} from 'node:url'
import {setTimeout as sleep} from 'node:timers/promises'
import {WebSocket} from 'ws'
import {shape} from './link.mjs'
import {credential,fixture} from './fixture.mjs'
import {createSecureContext} from 'node:tls'
import {readFileSync,readlinkSync,statfsSync} from 'node:fs'

const users=Number(process.env.USERS||10000),duration=Number(process.env.SECONDS_TO_RUN||86400)
const rooms=Number(process.env.ROOMS||100),per=users/rooms
if(!Number.isInteger(per)||per<2||duration<1)throw Error('load dimensions')
const burst=Number(process.env.BURST||10)
const loss=process.env.NET_LOSS==='1'
const remote=process.env.CANARY_CONFIG?external(process.env.CANARY_CONFIG,users,per):null
if(remote&&(loss||process.env.SHAPE==='1'))throw Error('use network shaping on dedicated test hosts')
if(!remote&&!process.argv[2]&&duration>=3600){
  const fs=statfsSync(process.env.TMPDIR||'/tmp')
  if(fs.bavail*fs.bsize<duration*rooms*(1+(burst-1)/60)*1200+1073741824)throw Error('Insufficient disk reserve for this duration')
}
const self=fileURLToPath(import.meta.url)
if(process.argv[2]==='host'){
  const actors=Array.from({length:users},(_,i)=>credential('u'+i,['r'+Math.floor(i/per)]))
  // Local fixture only. Force temporary unavailability to exercise retries
  // independently of whether a particular burst happens to hit the limit.
  let refusals=process.env.TEST_REFUSALS==='1'?rooms:0
  const f=await fixture(actors,{combine:process.env.COMBINE==="1",packed:process.env.PACKED==="1",writable:()=>{if(refusals>0){refusals--;return false}return true}})
  let peak=0
  const timer=setInterval(()=>peak=Math.max(peak,process.memoryUsage().rss),250)
  process.send({url:f.url,ca:f.ca.toString(),tokens:actors.map(a=>a.token)})
  process.on('message',async msg=>{
    if(msg==='stats'){
      const {user,system}=process.cpuUsage()
      const workers=f.store.shards.map(s=>readFileSync('/proc/'+s.proc.pid+'/stat','utf8').split(' '))
      process.send({stats:f.app.stats(),peak,cpu:(user+system)/1e6,
        workerTicks:workers.reduce((n,r)=>n+Number(r[13])+Number(r[14]),0)})
    }else{
      clearInterval(timer);await f.close();process.exit(0)
    }
  })
  process.on('disconnect',()=>process.exit(1))
}else{
  const host=remote?null:fork(self,['host'],{stdio:['ignore','inherit','inherit','ipc']})
  const reply=()=>new Promise((resolve,reject)=>{
    const stop=()=>reject(Error('gateway stopped'))
    host.once('exit',stop);host.once('message',m=>{host.off('exit',stop);resolve(m)})
  })
  const peers=[],totals={offered:0,attempts:0,retries:0,ack:0,delivered:0,errors:0,unexpectedClose:0,reconnects:0,gaps:0}
  const hist=new Uint32Array(60001)
  const distribution=()=>{
    const bins=new Uint32Array(60001)
    let count=0
    return {add(ms){bins[Math.max(0,Math.min(60000,ms))]++;count++},
      summary(){return {count,ms:[.5,.95,.99].map(q=>{
        let n=0
        return count?bins.findIndex(x=>(n+=x)>=count*q):null
      })}}}
  }
  const offeredBurst=distribution(),submittedBurst=distribution(),ackBurst=distribution()
  let maxLateMs=0
  let stopping=false,relay
  const retryTimers=new Set()
  try{
    const {url,ca,tokens}=remote??await reply()
    if(process.env.SHAPE==='1')relay=await shape(url)
    const ctx=createSecureContext({ca,minVersion:'TLSv1.3'})
    const starts=new Map()
    const shaped=new Uint32Array(60001),readyAt=new Float64Array(users)
    let shapedCount=0
    const outboxes=Array.from({length:rooms},()=>[])
    const retryCounts=new Uint8Array(rooms)
    function sendNext(i){
      const {ws,p}=peers[i*per+1]
      const entry=outboxes[i][0]
      if(entry&&!stopping){totals.attempts++;ws.send(JSON.stringify({...p,...entry}))}
    }
    async function connect(i){
      return new Promise((resolve,reject)=>{
        const room='r'+Math.floor(i/per),p={room,v:1}
        const ws=new WebSocket((relay&&i%20===2?relay.url:url)+'/v1/'+room,{secureContext:ctx,headers:{Authorization:'Bearer '+tokens[i]},handshakeTimeout:15000})
        peers[i]={ws,p}
        ws.on('error',e=>{totals.errors++;reject(e)})
        ws.on('close',()=>{if(!stopping&&!ws.planned)totals.unexpectedClose++})
        ws.on('message',raw=>{
          const m=JSON.parse(raw)
          if(m.op==='hello'){p.g=m.g;resolve();return}
          if(m.op==='error'&&['overload','busy','unavailable'].includes(m.error)){
            // Keep the original ID, payload and submission clock. Never let a
            // rejected head stall the room silently or inflate verified counts.
            const index=Math.floor(i/per)
            if(i%per!==1||outboxes[index][0]?.id!==m.id||retryCounts[index]>=8){
              totals.errors++;return
            }
            const backoff=Math.min(2000,100*2**retryCounts[index]++)
            const timer=setTimeout(()=>{
              retryTimers.delete(timer)
              if(!stopping){totals.retries++;sendNext(index)}
            },backoff*(0.5+Math.random()*0.5))
            retryTimers.add(timer)
            return
          }
          if(m.op==='ack'){
            const index=Math.floor(i/per)
            const head=outboxes[index].shift()
            if(head?.id!==m.id)totals.errors++
            else if(head.due!=null)ackBurst.add(Date.now()-head.due)
            retryCounts[index]=0;totals.ack++;sendNext(index)
          }
          else if(m.op==='event'){
            const id=Buffer.from(m.data,'base64').readUInt32LE()
            const key=room+'-'+id
            const item=starts.get(key)
            if(!item||item.seen.has(i)||m.room!==room||m.g!==p.g){totals.errors++;return}
            item.seen.add(i)
            if(item.seen.size===per)starts.delete(key)
            const delay=Date.now()-item.t
            if(item.due!=null){offeredBurst.add(Date.now()-item.due);submittedBurst.add(delay)}
            hist[Math.min(60000,Math.max(0,delay))]++
            if(i%20===2){
              // A receiver model, distinct from real TCP drops. Charge both
              // halves of a 400ms RTT plus serialized frame bytes at 64 kbit/s.
              readyAt[i]=relay?Date.now():Math.max(readyAt[i],Date.now()+400)+raw.length/8
              shaped[Math.min(60000,Math.round(readyAt[i]-item.t))]++
              shapedCount++
            }
            totals.delivered++
          }else if(m.op==='changed')totals.gaps++
          else totals.errors++
        })
      })
    }
    const start=Date.now()
    const parallel=relay?500:100
    for(let i=0;i<users;i+=parallel)
      await Promise.all(Array.from({length:Math.min(parallel,users-i)},(_,k)=>connect(i+k)))
    console.log(JSON.stringify({users,setupMs:Date.now()-start}))
    const stats=remote?.stats??(async()=>{const r=reply();host.send('stats');return r})
    if(loss){
      if(!process.env.PARENT_NET||readlinkSync('/proc/self/ns/net')===process.env.PARENT_NET)throw Error('requires a new network namespace')
      execFileSync('iptables',['-A','INPUT','-i','lo','-p','tcp','--dport',new URL(url).port,'--tcp-flags','PSH','PSH','-m','statistic','--mode','nth','--every','100','--packet','0','-j','DROP'])
    }
    const initial=await stats(),begin=Date.now()
    if(initial.stats.committed!==0||initial.stats.connections!==users)throw Error('need fresh dedicated deployment')
    let id=0
    let schedule=begin
    for(let sec=0;sec<duration;sec++){
      if(sec===Math.floor(duration/2)&&duration>=6){
        for(let wait=0;wait<3000&&starts.size;wait++)await sleep(10)
        const reconnect=[]
        for(let i=0;i<users;i+=20){
          peers[i].ws.planned=true;peers[i].ws.terminate();totals.reconnects++
          reconnect.push(connect(i))
        }
        await Promise.all(reconnect)
      }
      const rounds=sec%60===4?burst:1
      for(let r=0;r<rounds;r++){
        const due=rounds>1?schedule+r*100:null
        if(due!=null&&Date.now()<due)await sleep(due-Date.now())
        for(let room=0;room<rooms;room++){
          if(rounds===1&&room%10===0)await sleep(Math.max(0,schedule+room*1000/rooms-Date.now()))
          const {p}=peers[room*per+1]
          if(r===0&&sec%10===2){
            for(let j=0;j<per;j+=20){
              const receiver=peers[room*per+j].ws
              receiver.pause();setTimeout(()=>receiver.resume(),500)
            }
          }
          const data=Buffer.alloc(256)
          data.writeUInt32LE(++id);starts.set(p.room+'-'+id,{t:Date.now(),due,seen:new Set()})
          outboxes[room].push({op:'push',id:String(id),data:data.toString('base64')})
          if(due!=null){
            Object.defineProperty(outboxes[room].at(-1),'due',{value:due})
            maxLateMs=Math.max(maxLateMs,Date.now()-due)
          }
          if(outboxes[room].length===1)sendNext(room)
          totals.offered++
        }

      }
      if(sec%10===9)console.log(JSON.stringify({sec,...totals,...await stats()}))
      if(starts.size>rooms*60)throw Error('outstanding events over limit')
      schedule=Math.max(schedule+1000,Date.now());await sleep(schedule-Date.now())
    }
    for(let i=0;i<600&&starts.size;i++)await sleep(50)
    const end=await stats(),elapsed=(Date.now()-begin)/1000
    const pct=p=>{let n=0;return hist.findIndex(x=>(n+=x)>=totals.delivered*p)}
    const passed=starts.size===0&&totals.delivered===totals.offered*per&&totals.ack===totals.offered&&
      end.stats.committed===totals.offered&&!totals.errors&&!totals.unexpectedClose&&!totals.gaps
    const shapedPct=p=>{let n=0;return shaped.findIndex(x=>(n+=x)>=shapedCount*p)}
    const dropped=loss?Number(execFileSync('iptables',['-nvxL','INPUT'],{encoding:'utf8'}).split('\n').find(l=>l.includes('DROP')).trim().split(/\s+/)[0]):0
    console.log(JSON.stringify({passed,burst,scheduled:offeredBurst.summary(),submitted:submittedBurst.summary(),burstAck:ackBurst.summary(),maxLateMs,dropped,link:relay?"paced TLS":"modeled",profileMs:[shapedPct(.5),shapedPct(.95),shapedPct(.99)],shapedCount,elapsed,users,...totals,...end,deliveryMs:[pct(.5),pct(.95),pct(.99)],
      avgCores:(end.cpu-initial.cpu+(end.workerTicks-initial.workerTicks)/100)/elapsed}))
    if(!passed)process.exitCode=1
  }finally{
    stopping=true
    for(const timer of retryTimers)clearTimeout(timer)
    for(const peer of peers)peer?.ws.terminate()
    relay?.stop()
    if(host?.connected)host.send('stop')
  }
}
