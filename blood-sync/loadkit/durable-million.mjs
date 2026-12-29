// Disposable load harness. One room per 100 logical actors, 4 generator processes.
import {reference} from './reference.mjs'
import {Rooms} from '../sync/adapters/rooms.mjs'
import {once} from 'node:events'
import {spawn} from 'node:child_process'
import {mkdtemp,rm,readFile,mkdir} from 'node:fs/promises'
import {tmpdir} from 'node:os'
import {join,resolve} from 'node:path'
import {strict as assert} from 'node:assert'
const out=resolve(process.argv[2]??'results'),run=process.argv[3]??'native'
assert.match(run,/^[A-Za-z0-9_-]{1,24}$/)
await mkdir(out,{recursive:true})
const dir=await mkdtemp(join(tmpdir(),'million-')),path=join(dir,'rooms')
let store=await Rooms.open(path,4)
let transactions=0,app,records=0
const waiting=new Map(),pending=new Set()
function persist(m){
  // Cursor presence is ephemeral. All five durable rounds use native receipts.
  if(m.name==='cursor')return Promise.resolve()
  const topic=String(m.first),route=store.route(topic)
  return new Promise((resolve,reject)=>{
    let group=waiting.get(route)
    if(!group){
      group=[]
      waiting.set(route,group)
      setTimeout(()=>{
        waiting.delete(route)
        for(let i=0;i<group.length;i+=64){
          const batch=group.slice(i,i+64)
          transactions++
          const task=store.appendRooms(batch.map(x=>x.entry)).then(acks=>{
            assert.equal(acks.length,batch.length)
            acks.forEach((ack,j)=>{
              assert.equal(ack.seq,BigInt(batch[j].step+1))
              assert.equal(ack.replayed,false)
            })
            records+=acks.length
            batch.forEach(x=>x.resolve())
          }).catch(e=>batch.forEach(x=>x.reject(e))).finally(()=>pending.delete(task))
          pending.add(task)
        }
      },8)
    }
    group.push({step:m.step,entry:[topic,m.id,Buffer.from(JSON.stringify(m))],resolve,reject})
  })
}
try{
  app=reference(1000000,persist)
  app.server.listen(0,'127.0.0.1')
  await once(app.server,'listening')
  const child=spawn(process.execPath,['cli.mjs','local','scenarios/million.json',out,run],{
    stdio:['ignore','ignore','inherit'],env:{...process.env,LOAD_ORIGIN:'http://127.0.0.1:'+app.server.address().port}})
  const [code]=await once(child,'close')
  assert.equal(code,0)
  const summary=JSON.parse(await readFile(join(out,run+'-summary.json')))
  assert.ok(summary.passed)
  const metrics=app.metrics()
  assert.equal(metrics.verified,6000000)
  assert.equal(metrics.peakUsers,1000000)
  assert.equal(metrics.minVersion,6)
  assert.equal(records,50000)
  await store.close()
  store=await Rooms.open(path)
  let verified=0
  for(let offset=0;offset<1000000;offset+=2000){
    await Promise.all(Array.from({length:20},async(_,j)=>{
      const first=offset+j*100
      const {head,deltas}=await store.pull(String(first))
      assert.equal(head,5n)
      assert.equal(deltas.length,5)
      deltas.forEach((data,step)=>{
        const m=JSON.parse(data)
        assert.equal(m.first,first)
        assert.equal(m.step,step)
        assert.equal(m.name,['chat','document','document','game','game'][step])
        assert.equal(m.values.length,100)
        m.values.forEach((v,k)=>{
          const u=first+k
          assert.equal(v,step===0?'hi-'+u+'-0':step<=2?'line-'+u+'-v'+step:u%2?-1:1)
          verified++
        })
      })
    }))
  }
  assert.equal(verified,5000000)
  console.log(JSON.stringify({workers:summary.workers,verifiedAfterReopen:verified,transactions,records,...metrics}))
}finally{
  app?.close()
  await Promise.allSettled([...pending])
  await store.close()
  await rm(dir,{recursive:true,force:true})
}
