import assert from 'node:assert/strict'
import {setTimeout as sleep} from 'node:timers/promises'
import {fixture,credential} from './fixture.mjs'
import {Session} from './client.mjs'

const users=Number(process.argv[2]??500)
if(!Number.isInteger(users)||users<1||users>4000)throw Error('Expected 1..4000 local clients')
const chaos=process.argv.includes('--restart')
const {default:os}=await import('node:os')
if(chaos && os.platform()!=='linux')throw Error('Worker crash test requires Linux')
const actors=Array.from({length:users},(_,i)=>credential('user'+i))
const catchupBytes=process.argv.includes('--adaptive')?16384:4096
const {app,store,url,ca,close}=await fixture(actors,{catchupBytes})
const sessions=[]
const connect=i=>Session.connect({url,ca,token:actors[i].token,room:'chat'})
if(chaos)store.supervise()
let reads=0,retries=0
const read=store.pull.bind(store)
store.pull=(...args)=>{reads++;return read(...args)}
async function request(session,frame){
  for(let n=0;;n++){
    try{return await session.request(frame)}
    catch(e){
      if(n>=8||!['busy','overload','unavailable'].includes(e.message))throw e
      retries++
      await sleep(20+Math.random()*Math.min(1000,30*2**n))
    }
  }
}
try{
  for(let i=0;i<users;i+=25)sessions.push(...await Promise.all(actors.slice(i,i+25)
    .map((_,j)=>connect(i+j))))
  // Each assignment targets the same cell. The committed sequence decides the winner.
  const frames=sessions.map((_,i)=>({op:'push',id:'paint'+i,
    data:Buffer.from(JSON.stringify({pixel:42,color:i})).toString('base64')}))
  const cpu=process.cpuUsage(),start=performance.now()
  const expected=[],times=[]
  const writes=sessions.map(async(s,i)=>{
    const ack=await request(s,frames[i])
    times.push(performance.now()-start)
    assert.equal(ack.op,'ack')
    expected[Number(ack.seq)-1]=frames[i].data
  })
  const dispatchMs=performance.now()-start
  await Promise.all(writes)
  assert.equal(new Set(expected).size,users)
  assert.equal(expected.length,users)
  assert.equal(Object.keys(expected).length,users)
  const writeRetries=retries
  let replayed=0
  if(chaos){
    const index=store.generations.indexOf(sessions[0].base.g)
    const worker=store.shards[index]
    worker.proc.kill('SIGKILL')
    await worker.closed
    const reconnect=[]
    for(let i=0;i<users;i+=5){sessions[i].close(); reconnect.push(i)}
    for(let n=0;n<200&&!store.available(index);n++)await sleep(20)
    assert.ok(store.available(index))
    for(let n=0;n<reconnect.length;n+=25)await Promise.all(reconnect.slice(n,n+25).map(async i=>{
      sessions[i]=await connect(i)
      const ack=await request(sessions[i],frames[i])
      assert.equal(ack.replayed,true)
      assert.equal(expected[Number(ack.seq)-1],frames[i].data)
      replayed++
    }))
  }
  await Promise.all(sessions.map(async s=>{
    let after=0
    while(after<users){
      const page=await request(s,{op:'pull',after:String(after)})
      assert.equal(page.after,String(after))
      assert.equal(page.head,String(users))
      assert.ok(page.deltas.length)
      assert.deepEqual(page.deltas,expected.slice(after,after+page.deltas.length))
      after+=page.deltas.length
      assert.equal(page.next,String(after))
      s.send({op:'applied',next:page.next})
    }
  }))
  const elapsedMs=performance.now()-start,usage=process.cpuUsage(cpu)
  times.sort((a,b)=>a-b)
  const {pulled,overload,slow}=app.stats()
  console.log(JSON.stringify({users,chaos,catchupBytes,replayed,dispatchMs,acks:times.length,ackP95Ms:times[Math.ceil(users*.95)-1],elapsedMs,
    verifiedDeliveries:users*users,winningColor:JSON.parse(Buffer.from(expected.at(-1),'base64')).color,
    pulled,reads,writeRetries,retries,overload,slow,combinedNodeCpuMs:(usage.user+usage.system)/1000,
    combinedNodeMaxRssKiB:process.resourceUsage().maxRSS}))
}finally{for(const s of sessions)s.close();await close()}
