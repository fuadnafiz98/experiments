import {spawn,execFileSync} from 'node:child_process'
import {createInterface} from 'node:readline'
import {mkdtempSync,rmSync} from 'node:fs'
import {once} from 'node:events'
import {setTimeout as sleep} from 'node:timers/promises'
import assert from 'node:assert/strict'
import {WebSocket} from 'ws'
import {Tail} from '../../service/early.mjs'
import {digest} from '../../service/gateway.mjs'
import {Rooms} from '../../rooms.mjs'

const [relay,rounds='20',mode='1']=process.argv.slice(2),base=mkdtempSync((process.env.TMPDIR??'/tmp')+'/crash-'),dir=base+'/store'
const here=new URL('.',import.meta.url).pathname,rooms=2,per=5,writers=3,topics=[0,1].map(i=>digest(JSON.stringify(['one','r'+i])))
const people=Array.from({length:rooms*per},(_,i)=>({room:Math.floor(i/per),writes:i%per<writers,tail:new Tail(),history:[],pending:new Map(),n:0,early:new Set(),acked:new Set()}))
const total={kills:0,shownThenLost:0,shownThenLostKills:0,ackedLost:0,workerKills:0,abandoned:0,resent:0,pulls:0,edits:0,shown:0}
let server,dying=false
async function start(){
  server=spawn(process.execPath,[here+'heavy-serve.mjs',relay],{detached:true,stdio:['pipe','pipe','ignore'],env:{...process.env,CROWD:rooms+'x'+per,BEHIND_PROXY:'1',STORE:dir,EARLY:mode,TMPDIR:base}})
  const [line]=await once(createInterface({input:server.stdout}),'line');return JSON.parse(line)
}
function connect(p,i,{port,tokens}){return new Promise((ok,no)=>{
  const ws=new WebSocket(`ws://127.0.0.1:${port}/live`,{perMessageDeflate:false,headers:{authorization:'Bearer '+tokens.slice(i*43,i*43+43)}})
  const save=(_,data)=>p.history.push(String(data))
  let g,pulling=false,target=0n
  const say=m=>{if(ws.readyState===1)ws.send(JSON.stringify({v:1,room:'r'+p.room,g,...m}))}
  const pull=()=>{if(!pulling&&g){pulling=true;total.pulls++;say({op:'pull',id:'pull',after:String(p.tail.cursor)})}}
  p.tail.lost();p.ws=ws
  p.push=(id,text)=>say({op:'push',id,data:Buffer.from(text).toString('base64')})
  p.pull=pull
  ws.on('error',()=>{});ws.on('close',()=>{
    no(Error('closed'));if(!dying&&p.ws===ws)setTimeout(()=>!dying&&connect(p,i,{port,tokens}).then(()=>{for(const [id,text] of p.pending)p.push(id,text)},()=>{}),50)
  })
  ws.on('message',(data,binary)=>{
    if(binary){
      if(data.readBigUInt64LE()>>62n===2n){p.early.add(String(data.subarray(8)));total.shown++}
      p.tail.take(data,save);if(p.tail.behind)pull();return
    }
    const m=JSON.parse(data)
    if(m.op==='hello'){g=m.g;if(m.early)say({op:'early'});pull();return}
    if(m.op==='changed'){pull();return}
    if(m.op==='page'){
      say({op:'applied',next:m.next})
      p.tail.page(BigInt(m.after),m.deltas.map(d=>Buffer.from(d,'base64')),BigInt(m.head),save)
      pulling=false;if(p.tail.behind)pull();else ok()
    }else if(m.op==='ack'){const text=p.pending.get(m.id);p.pending.delete(m.id);p.acked.add(text)}
    else if(m.op==='error'){if(m.id==='pull'){pulling=false;setTimeout(pull,20)}else setTimeout(()=>{if(p.pending.has(m.id))p.push(m.id,p.pending.get(m.id))},20)}
  })
})}
async function settled(){
  const until=Date.now()+6000
  while(people.some(p=>p.pending.size)&&Date.now()<until)await sleep(5)
  assert.ok(people.every(p=>!p.pending.size),'every kept edit is acknowledged')
  for(;;){const most=topics.map((_,r)=>Math.max(...people.filter(p=>p.room===r).map(p=>p.history.length)));if(people.every(p=>p.history.length===most[p.room]&&!p.tail.behind&&!p.tail.shown.size)||Date.now()>until)break;await sleep(5)}
  for(const p of people){
    assert.deepEqual(p.history,people[p.room*per].history,'one history');assert.equal(p.tail.shown.size,0,'nothing left unsaved')
    assert.equal(new Set(p.history).size,p.history.length,'exactly once')
    for(const text of p.acked)assert.ok(people[p.room*per].history.includes(text),'acknowledged edit present')
  }
}
async function disk(){
  const store=await Rooms.open(dir),all=[]
  for(const topic of topics){
    const list=[];let at=0n,page
    do{page=await store.pull(topic,at);list.push(...page.deltas.map(String));at=page.next}while(at<page.head)
    all.push(list)
  }
  await store.close();return all
}
const limit=setTimeout(()=>{console.error('stuck',JSON.stringify(people.map(p=>[String(p.tail.cursor),String(p.tail.wanted),p.pending.size])));try{process.kill(-server.pid,'SIGKILL')}catch{}process.exit(1)},Number(rounds)*12000+20000)
try{
  for(let round=0;round<=+rounds;round++){
    const info=await start();dying=false
    await Promise.all(people.map((p,i)=>connect(p,i,info)))
    for(const p of people){
      if(round%2&&p===people[0]){total.abandoned+=p.pending.size;p.pending.clear()}
      for(const [id,text] of p.pending){p.push(id,text);total.resent++}
    }
    await settled()
    for(const p of people){
      p.early.clear();p.acked.clear()
    }
    if(round===+rounds)break
    let end=performance.now()+60+Math.random()*60,strike=process.env.WORKERS==='1'?end-40:Infinity
    while(performance.now()<end||strike<Infinity){
      if(performance.now()>strike){
        const pids=execFileSync('pgrep',['-P',String(server.pid),'-x','worker']).toString().trim().split('\n')
        process.kill(+pids[Math.floor(Math.random()*pids.length)],'SIGKILL');total.workerKills++;strike=Infinity;end=performance.now()+60
      }
      const p=people[Math.floor(Math.random()*people.length)]
      if(p.writes&&p.pending.size<6){const id='e'+p.n++,text=people.indexOf(p)+':'+id;p.pending.set(id,text);p.push(id,text);total.edits++}
      await sleep(1)
    }
    if(process.env.WORKERS==='1')await settled()
    dying=true;const gone=people.map(p=>p.ws.readyState>1||new Promise(r=>p.ws.once('close',r)));process.kill(-server.pid,'SIGKILL');await once(server,'exit');await Promise.all(gone)
    const kept=await disk(),lost=new Set();total.kills++
    for(const p of people){
      for(const text of p.early)if(!kept[p.room].includes(text))lost.add(text)
      for(const text of p.acked)if(!kept[p.room].includes(text))total.ackedLost++
      assert.deepEqual(p.history,kept[p.room].slice(0,p.history.length),'confirmed history is on disk')
    }
    total.shownThenLost+=lost.size;if(lost.size)total.shownThenLostKills++
  }
  assert.equal(total.ackedLost,0);console.log(JSON.stringify({mode,...total}))
}finally{clearTimeout(limit);try{process.kill(-server.pid,'SIGKILL')}catch{}rmSync(base,{recursive:true,force:true})}
process.exit(0)
