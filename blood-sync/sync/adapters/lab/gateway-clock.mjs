import {fixture,credential} from '../service/fixture.mjs'
import {Session} from '../service/client.mjs'
import {once} from 'node:events'
import {strict as assert} from 'node:assert'
import {setTimeout as wait} from 'node:timers/promises'
import {random} from './random.mjs'
import {createHash} from 'node:crypto'

async function scenario(seed){
  const pick=random(seed)
  const actors=Array.from({length:6},(_,i)=>credential('clock'+i))
  const queue=[],sessions=[],trace=[]
  let now=1000,beat
  for(const a of actors)a.entry.expires=100000
  const scheduler={defer:fn=>queue.push(fn),now:()=>now,every:fn=>{beat=fn;return fn},cancel:()=>{beat=null}}
  const {app,url,ca,close}=await fixture(actors,{scheduler})
  async function until(fn){
    for(let i=0;i<2000;i++){if(fn())return;await wait(1)}
    throw Error('missing scheduler barrier')
  }
  async function flush(){
    while(queue.length)await queue.shift()()
  }
  try{
    for(const a of actors)sessions.push(await Session.connect({url,ca,room:'chat',token:a.token}))
    let admitted=0,reads=0,applied=0
    for(let round=0;round<6;round++){
      const order=[...sessions.keys()],expected=[],writes=[]
      while(order.length){
        const i=order.splice(pick(order.length),1)[0]
        const data=Buffer.from([round,i]).toString('base64')
        expected.push(data)
        writes.push(sessions[i].request({op:'push',id:'r'+round,data}))
        admitted++
        await until(()=>app.stats().admitted===admitted)
      }
      assert.equal(app.stats().waiting,6)
      now+=pick(150)+200
      await flush()
      const acks=await Promise.all(writes)
      acks.forEach((a,i)=>assert.equal(a.seq,String(round*6+i+1)))
      const pulls=sessions.map(s=>s.request({op:'pull',after:String(round*6)}))
      reads+=5
      await until(()=>app.stats().sharedPulls===reads)
      await flush()
      const pages=await Promise.all(pulls)
      pages.forEach((p,i)=>{
        assert.deepEqual(p.deltas,expected)
        if(round!==5||i!==0){sessions[i].send({op:'applied',next:p.next});applied++}
      })
      await until(()=>app.stats().applied===applied)
      trace.push([now,expected,acks.map(a=>a.seq)])
    }
    const stalled=once(sessions[0],'offline')
    now+=30001
    for(let i=0;i<150;i++)beat()
    await stalled
    await until(()=>app.stats().connections===5)
    assert.equal(app.stats().storeReads,6)
    assert.equal(app.stats().queued,0)
    return createHash('sha256').update(JSON.stringify(trace)).digest('hex')
  }finally{for(const s of sessions)s.close();await close()}
}
const first=Number(process.argv[2]??1),runs=Number(process.argv[3]??4),digests=[]
for(let i=0;i<runs;i++){
  const hash=await scenario(first+i)
  assert.equal(await scenario(first+i),hash)
  digests.push(hash)
}
console.log(JSON.stringify({first,runs,passes:2,actors:6,digests}))
