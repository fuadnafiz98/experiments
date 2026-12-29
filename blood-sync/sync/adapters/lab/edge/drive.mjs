import {spawn,execFileSync} from 'node:child_process'
import {createInterface} from 'node:readline'
import {readFileSync,writeFileSync,mkdtempSync} from 'node:fs'
import {tmpdir} from 'node:os'
import {once} from 'node:events'
import {setTimeout as sleep} from 'node:timers/promises'
import {fileURLToPath} from 'node:url'
import assert from 'node:assert/strict'
import {WebSocket} from 'ws'
const env=process.env,here=fileURLToPath(new URL('.',import.meta.url))
const rooms=Number(env.ROOMS??100),readers=Number(env.READERS??99),bursts=Number(env.BURSTS??2),gap=Number(env.GAP??1400)
const rounds=bursts*10,clients=rooms*readers
const [relayBin,readerBin]=process.argv.slice(2)
if(env.INSIDE&&!env.SCOPED){
  const r=spawn('systemd-run',[...scope(),process.execPath,process.argv[1],relayBin,readerBin],{stdio:'inherit',env:{...env,SCOPED:'1'}})
  process.exit((await once(r,'exit'))[0]??1)
}
function scope(){
  const a=['--user','--scope','-q','-p','MemorySwapMax=0','-p','MemoryMax='+(env.MEM??'1G')]
  if(env.CPU)a.push('-p','CPUQuota='+env.CPU+'%','-p','CPUQuotaPeriodSec='+(env.PERIOD??'10ms'))
  if(env.SERVER_NET)a.push('nsenter','--net='+env.SERVER_NET)
  return env.CORES?[...a,'taskset','-c',env.CORES]:a
}
const shares=(env.SHARES??'100').split(',').map(Number)
const region=(room,reader)=>{let k=(reader*61+room*17)%100,i=0;while(k>=shares[i])k-=shares[i++];return i}
const nodeFlags=['--max-old-space-size='+(env.HEAP??96),'--max-semi-space-size='+(env.SEMI??4)]
const command=env.VM?[here+'vm.sh']:[process.execPath,...nodeFlags,here+'serve.mjs',relayBin]
const server=env.INSIDE?spawn(command[0],command.slice(1),{stdio:['pipe','pipe','inherit']}):
  spawn('systemd-run',[...scope(),...command],{stdio:['pipe','pipe','inherit'],env:{...env,MALLOC_ARENA_MAX:'2'}})
const lines=createInterface({input:server.stdout})
let final
const info=JSON.parse((await once(lines,'line',{signal:AbortSignal.timeout(Number(env.BOOT??30000))}))[0])
lines.on('line',l=>{const m=JSON.parse(l);if(m.final)final=m.final})
if(env.VM){info.pid=server.pid;info.ca=mkdtempSync(tmpdir()+'/ca-')+'/cert';writeFileSync(info.ca,info.certificate)}
const group='/sys/fs/cgroup'+readFileSync('/proc/'+info.pid+'/cgroup','utf8').trim().slice(3)
const usage=()=>Object.fromEntries(readFileSync(group+'/cpu.stat','utf8').trim().split('\n').map(l=>{const [k,v]=l.split(' ');return [k,Number(v)]}))
const stat=()=>readFileSync('/proc/stat','utf8').split('\n').filter(l=>l.startsWith('cpu')).map(l=>l.split(/ +/).slice(1).map(Number))
const busy=()=>stat()[0]
const processes=()=>Object.fromEntries(readFileSync(group+'/cgroup.procs','utf8').trim().split('\n').map(pid=>{
  const [,name,rest]=readFileSync('/proc/'+pid+'/stat','utf8').match(/\((.*)\) (.*)/),v=rest.split(' ')
  return [pid,{name,user:10*v[11],sys:10*v[12]}]
}))
const cores=(env.CORES??'').split(',').filter(Boolean).flatMap(p=>{const [a,b=a]=p.split('-').map(Number);return Array.from({length:b-a+1},(_,i)=>a+i)})
const coreMs=()=>{const s=stat();return cores.map(c=>s[c+1]).map(v=>({all:10*(v[0]+v[1]+v[2]+v[5]+v[6]),soft:10*(v[5]+v[6])})).reduce((a,b)=>({all:a.all+b.all,soft:a.soft+b.soft}),{all:0,soft:0})}
const outside=(bin,args)=>env.LOAD_CORES&&!env.INSIDE?['taskset',['-c',env.LOAD_CORES,bin,...args]]:[bin,args]
const [bin,args]=outside(readerBin,[info.port,info.ca,rooms,readers,rounds,env.INSIDE?1:env.READ_THREADS??2].map(String))
const ns=()=>Number(process.hrtime.bigint()),ms=t=>(ns()-t)/1e6
const load=spawn(bin,args,{stdio:['pipe','pipe','inherit']})
const joinStart=ns()
const loadExit=once(load,'close'),data=[]
load.stdin.end(info.tokens)
const pct=a=>[.5,.95,.99].map(q=>+a.sort((x,y)=>x-y)[Math.ceil(q*a.length)-1].toFixed(2))
const acks=[],own=[],writers=[],expected=[]
const timeout=setTimeout(()=>{load.kill();server.kill();console.error('timeout');process.exit(2)},Number(env.TIMEOUT??90000))
const [ready]=await Promise.race([once(load.stdout,'data'),loadExit.then(()=>{throw Error('load generator stopped')})])
assert.equal(ready.toString(),'R')
const joinMs=Math.round(ms(joinStart))
load.stdout.on('data',b=>data.push(b))
const ca=readFileSync(info.ca)
await Promise.all(info.writers.map(async(token,i)=>{
  const room='r'+i,ws=new WebSocket(info.url+'/v1/'+room,{ca,headers:{Authorization:'Bearer '+token},...env.SHARES&&{localAddress:`10.9.${(env.WRITERS==='near'?0:region(i,0))+1}.1`}})
  const {g}=JSON.parse((await once(ws,'message'))[0]),q=[]
  let sent=0
  const send=()=>{while(sent<Math.min(q.length,Number(env.WINDOW??1))){const id=q[sent++];ws.send(JSON.stringify({v:1,g,op:'push',room,id:String(id),data:expected[id].data}))}}
  let seq=0
  ws.on('message',raw=>{
    const m=JSON.parse(raw)
    if(m.op==='ack'){assert.equal(m.id,String(q[0]));const id=q.shift();sent--;acks[id]=ms(expected[id].due);send();return}
    if(m.op==='changed'){while(seq<Number(m.head)){const id=i+1+rooms*seq++;own[id]=ms(expected[id].due)}return}
    assert.equal(m.op,'event')
    const b=Buffer.from(m.data,'base64'),id=b.readUInt32LE()
    assert.equal(id,i+1+rooms*seq++);assert.deepEqual(b,expected[id].payload)
    own[id]=ms(expected[id].due)
  })
  writers[i]={ws,offer(id){q.push(id);send()}}
}))
for(let id=1;id<=rounds*rooms;id++){
  const payload=Buffer.alloc(256);payload.writeUInt32LE(id)
  expected[id]={due:0,payload,data:payload.toString('base64')}
}
const count=a=>a.reduce(n=>n+1,0)
await sleep(1000)
const memoryIdle=Number(readFileSync(group+'/memory.current'))
const deadlines=[]
let begin=ns(),maxLateMs=0,before=usage(),coreBefore=coreMs(),split=processes(),host=busy(),started=begin
for(let r=0;r<rounds;r++){
  if(r&&r%10===0){
    if(gap){
      await sleep(gap);for(let i=0;i<300&&count(acks)<r*rooms;i++)await sleep(10);assert.equal(count(acks),r*rooms,'burst did not finish within the pause')
      before=usage();coreBefore=coreMs();split=processes();begin=ns()
    }else begin+=1e9
  }
  const due=begin+(r%10)*1e8
  deadlines.push(due)
  while(ns()<due)await sleep(Math.max(0,-ms(due)))
  for(let j=0;j<rooms;j++){
    const i=(j+(r%2?0:rooms>>1))%rooms,id=1+r*rooms+i
    expected[id].due=due;writers[i].offer(id)
  }
  maxLateMs=Math.max(maxLateMs,ms(due))
}
const [code]=await loadExit
assert.equal(code,0,'load generator failed')
for(let i=0;i<200&&count(own)<rounds*rooms;i++)await sleep(10)
const after=usage(),coreAfter=coreMs(),splitAfter=processes(),hostAfter=busy()
const elapsed=ms(started)
const memoryPeak=Number(readFileSync(group+'/memory.peak'))
const memoryDetail=Object.fromEntries(readFileSync(group+'/memory.stat','utf8').trim().split('\n').map(l=>l.split(' ')).filter(([k])=>['anon','file','sock','slab','shmem'].includes(k)).map(([k,v])=>[k,+(v/1048576).toFixed(1)]))
const result=Buffer.concat(data)
assert.equal(result.length,rounds*clients*8);assert.equal(count(acks),rounds*rooms);assert.equal(count(own),rounds*rooms)
const perBurst=[],perRegion=shares.map(()=>[])
for(let b=0;b<bursts;b++){
  const all=own.slice(1+b*10*rooms,1+(b+1)*10*rooms),perRound=[]
  for(let r=b*10;r<b*10+10;r++){
    const one=[]
    for(let i=0;i<clients;i++){
      const t=(Number(result.readBigInt64LE((r*clients+i)*8))-deadlines[r])/1e6
      assert(t>=0);one.push(t);all.push(t);perRegion[region(Math.floor(i/readers),i%readers)].push(t)
    }
    perRound.push(pct(one)[1])
  }
  perBurst.push({deliveries:all.length,scheduledMs:pct(all),ackMs:pct(acks.slice(1+b*10*rooms,1+(b+1)*10*rooms)),roundP95:perRound})
}
server.stdin.end()
for(const w of writers)w.ws.terminate()
await once(server,'exit');clearTimeout(timeout)
assert.equal(final.committed,rounds*rooms);assert.equal(final.relay.deliveries,rounds*clients);assert.equal(final.relay.slow,0)
const hostTotal=hostAfter.reduce((a,b)=>a+b)-host.reduce((a,b)=>a+b)-(hostAfter[8]+hostAfter[9]-host[8]-host[9])
const p95=perBurst.map(b=>b.scheduledMs[1])
console.log(JSON.stringify({
  profile:{vm:env.VM??null,guestMemory:env.VM?env.GUEST_MEM??'1G':undefined,cpuQuota:env.CPU??null,cores:env.CORES??null,memory:env.MEM??'1G',inside:!!env.INSIDE,lanes:final.relay.lanes,netns:env.NETNS??null,tmp:env.TMPDIR?'custom':'default',rooms,readers,bursts,gap},
  regions:env.SHARES?perRegion.map((v,i)=>({path:env.REGIONS?.split(' ')[i],deliveries:v.length,ms:pct(v)})):undefined,joinMs,writers:env.WRITERS??'mixed',window:Number(env.WINDOW??1),
  worstP95:Math.max(...p95),worstP99:Math.max(...perBurst.map(b=>b.scheduledMs[2])),passed:Math.max(...p95)<Number(env.TARGET_MS??100),
  deliveries:rounds*(clients+rooms),commits:final.sharedCommits,gather:env.GATHER!=='0',linger:Number(env.LINGER??0),front:env.FRONT||null,bursts:perBurst,maxLateMs:+maxLateMs.toFixed(2),
  recordsPerDelivery:+(final.relay.records/final.relay.deliveries).toFixed(3),
  cpuMsPerRound:+((after.usage_usec-before.usage_usec)/1e3/(gap?10:rounds)).toFixed(1),
  coreMsPerRound:+((coreAfter.all-coreBefore.all)/(gap?10:rounds)).toFixed(1),softirqMsPerRound:+((coreAfter.soft-coreBefore.soft)/(gap?10:rounds)).toFixed(1),
  processMsPerRound:Object.entries(splitAfter).filter(([p])=>split[p]).map(([p,a])=>[a.name,...['user','sys'].map(k=>+((a[k]-split[p][k])/(gap?10:rounds)).toFixed(1))]),
  throttledMs:+(((after.throttled_usec??0))/1e3).toFixed(0),
  hostBusy:+(1-(hostAfter[3]+hostAfter[4]-host[3]-host[4])/hostTotal).toFixed(2),elapsedMs:Math.round(elapsed),
  memoryIdleMiB:memoryIdle>>20,memoryPeakMiB:Math.round(memoryPeak/1048576),memoryMiB:memoryDetail,
  relayPeakMiB:final.relay.peakKiB>>10,nodePeakMiB:final.nodePeakKiB>>10
}))
process.exit(0)
