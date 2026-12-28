import {spawn} from 'node:child_process'
import {once} from 'node:events'
import {setTimeout as sleep} from 'node:timers/promises'
import {strict as assert} from 'node:assert'
import {WebSocket} from 'ws'
import {fixture,credential} from '../../service/fixture.mjs'

const warm=!!process.env.WARM
const rounds=warm?20:10
const actors=Array.from({length:100},(_,i)=>credential('w'+i,['r'+i]))
const direct=!!process.env.DIRECT
const f=await fixture(actors,{packed:true})
if(direct){
  for(const name of ['appendRooms','append']){
    const append=f.store[name].bind(f.store)
    f.store[name]=async(...args)=>{
      const receipts=await append(...args)
      const rows=name==='append'?args[1]:args[0]
      assert.equal(receipts.length,rows.length)
      for(let i=0;i<rows.length;i++){
        assert(!receipts[i].replayed)
        relay.stdin.write(rows[i].at(-1))
      }
      return receipts
    }
  }
}
const relay=spawn(process.argv[2],[f.dir+'/cert',f.dir+'/key'],{stdio:['pipe','pipe','inherit']})
const exit=once(relay,'exit')
const data=[],acks=[],deliveries=[],writers=[],expected=[],pending=actors.map(()=>[])
const ns=()=>Number(process.hrtime.bigint())
const ms=t=>(ns()-t)/1e6
const pct=a=>[.5,.95,.99].map(q=>+a.sort((a,b)=>a-b)[Math.ceil(q*a.length)-1].toFixed(2))
const timeout=setTimeout(()=>{relay.kill();throw Error('timeout')},90000)
try{
  const [ready]=await once(relay.stdout,'data')
  assert.equal(ready.toString(),'R')
  relay.stdout.on('data',b=>data.push(b))
  await Promise.all(actors.map(async({token},i)=>{
    const room='r'+i
    const ws=new WebSocket(f.url+'/v1/'+room,{ca:f.ca,headers:{Authorization:'Bearer '+token}})
    const [raw]=await once(ws,'message')
    const {g,op}=JSON.parse(raw)
    assert.equal(op,'hello')
    const q=pending[i]
    function send(){if(q.length)ws.send(JSON.stringify({v:1,g,op:'push',room,id:String(q[0]),data:expected[q[0]].data}))}
    let seq=0
    ws.on('message',raw=>{
      const m=JSON.parse(raw)
      assert.equal(m.g,g);assert.equal(m.room,room)
      if(m.op==='ack'){
        assert.equal(m.id,String(q[0]))
        acks.push(ms(expected[q.shift()].due));send();return
      }
      assert.equal(m.op,'event')
      const b=Buffer.from(m.data,'base64'),id=b.readUInt32LE()
      assert.equal(id,i+1+100*seq++)
      assert.deepEqual(b,expected[id].payload)
      deliveries.push(ms(expected[id].due))
      if(!direct)relay.stdin.write(b)
    })
    writers[i]={ws,offer(id){if(q.push(id)===1)send()}}
  }))
  for(let id=1;id<=rounds*100;id++){
    const payload=Buffer.alloc(256)
    payload.writeUInt32LE(id)
    expected[id]={due:0,payload,data:payload.toString('base64')}
  }
  await sleep(1000)
  let begin=ns()
  const deadlines=[]
  let maxLateMs=0
  for(let r=0;r<rounds;r++){
    if(r===10){
      await sleep(1400)
      assert.equal(acks.length,1000);assert.equal(deliveries.length,1000)
      begin=ns()
    }
    const due=begin+(r%10)*1e8
    deadlines.push(due)
    while(ns()<due)await sleep(-ms(due))
    for(let j=0;j<100;j++){
      const i=(j+(r%2?0:50))%100
      const id=1+r*100+i
      expected[id].due=due
      writers[i].offer(id)
    }
    maxLateMs=Math.max(maxLateMs,ms(due))
  }
  assert.equal((await exit)[0],0)
  if(!relay.stdout.readableEnded)await once(relay.stdout,'end')
  const result=Buffer.concat(data)
  assert.equal(acks.length,rounds*100);assert.equal(deliveries.length,rounds*100)
  const cold=warm?deliveries.splice(0,1000):null
  const coldAcks=warm?acks.splice(0,1000):null
  const writerMs=pct(acks),perRound=[]
  for(let i=0;i<rounds*9900;i++){
    const elapsed=(Number(result.readBigInt64LE(i*8))-deadlines[Math.floor(i/9900)])/1e6
    assert(elapsed>=0)
    if(warm&&i<99000)cold.push(elapsed)
    else {
      deliveries.push(elapsed)
      const round=perRound[Math.floor(i/9900)%10]??=[]
      round.push(elapsed)
    }
  }
  const edgePeakKiB=Number(result.subarray(rounds*9900*8).toString())
  const {committed,connections}=f.app.stats()
  assert.equal(committed,rounds*100);assert.equal(connections,100);assert(edgePeakKiB>0)
  const firstBurst=warm?{scheduledMs:pct(cold),writerMs:pct(coldAcks),deliveries:cold.length}:undefined
  console.log(JSON.stringify({
    warm,firstBurst,defaultAck:!!process.env.DEFAULT_ACK,pin:!!process.env.PIN,
    parallel:!!process.env.PARALLEL,prime:!!process.env.PRIME,cacheTx:!!process.env.CACHE_TX,
    direct,transport:process.env.LOCAL_STREAM?"unix":"tcp",grouped:!!process.env.GROUP_POLL,
    reuse:!!process.env.REUSE,readerP95:perRound.map(a=>pct(a)[1]),pairs:process.env.PAIRS!=null,
    committed,connections,readerConnections:9900,deliveries:deliveries.length,
    scheduledMs:pct(deliveries),writerMs,maxLateMs,edgePeakKiB,nodePeakKiB:process.resourceUsage().maxRSS
  }))
}finally{
  clearTimeout(timeout)
  for(const w of writers)w?.ws.terminate()
  relay.kill()
  await f.close()
}
