// Logical time only. Never let a native I/O completion choose the next actor.
import {strict as assert} from 'node:assert'
import {createHash} from 'node:crypto'
import {mkdtemp,rm,writeFile,readFile} from 'node:fs/promises'
import {join} from 'node:path'
import {tmpdir} from 'node:os'
import {Replica} from '../service/client.mjs'
import {Rooms} from '../rooms.mjs'
import {random} from './random.mjs'

const first=Number(process.argv[2]??1),runs=Number(process.argv[3]??1)
assert.ok(Number.isInteger(runs)&&runs>0)
const totals={}
function hit(k){totals[k]=(totals[k]??0)+1}
async function run(seed,keep,probe=false){
  const randomInt=random(seed),dir=await mkdtemp(join(tmpdir(),'blood-sim-'))
  const trace=[],path=join(dir,'server'),events=[],actors=[],rooms=new Map()
  let now=0,index=0,faults=true,server,steps=0,workload=[]
  const log=(...args)=>trace.push([now,...args])
  function schedule(delay,fn){events.push({at:now+delay,order:index++,fn})}
  function check(a){
    const data=[...a.replica.values()].map(buf=>Buffer.from(buf).toString('base64'))
    assert.equal(a.replica.cursor(),String(data.length))
    assert.ok(data.length>=a.seen)
    assert.deepEqual(data,a.room.log.slice(0,data.length))
    a.seen=data.length
    const pending=a.replica.db.prepare('select id,data from pending order by rowid').all()
    const expected=[...a.issued].filter(([id])=>!a.confirmed.has(id))
    assert.deepEqual(pending.map(r=>[r.id,Buffer.from(r.data).toString('base64')]),expected)
    hit('prefixAndOutboxChecks')
  }
  async function commit(a,m){
    const key=a.name+'-'+m.id
    assert.equal(a.issued.get(m.id),m.data)
    assert.equal(m.id,String(a.confirmed.size+1),'writer FIFO violated')
    const [ack]=await server.append(a.room.name,[[key,Buffer.from(m.data,'base64')]])
    const prior=a.room.ids.get(key)
    assert.equal(ack.replayed,prior!==undefined)
    if(!prior){
      a.room.log.push(m.data)
      a.room.ids.set(key,a.room.log.length)
      hit('commits')
    }else hit('replayed')
    assert.equal(ack.seq,BigInt(a.room.ids.get(key)))
    log('commit',key,String(ack.seq),ack.replayed)
    return {op:'ack',id:m.id,seq:String(ack.seq)}
  }
  async function read(a,m){
    const data=await server.pull(a.room.name,BigInt(m.after))
    const offset=Number(m.after)
    assert.equal(data.head,BigInt(a.room.log.length))
    assert.deepEqual(data.deltas.map(b=>b.toString('base64')),a.room.log.slice(offset,Number(data.next)))
    const deltas=data.deltas.slice(0,1+randomInt(5)).map(b=>b.toString('base64'))
    return {op:'page',after:m.after,next:String(offset+deltas.length),head:String(data.head),deltas}
  }
  function rpc(a,m){
    const fate=faults?randomInt(12):11
    log(a.name,'send',m.op,m.id??m.after,fate)
    return new Promise((resolve,reject)=>{
      function fail(kind){hit(kind);log(a.name,kind);reject(Error(kind))}
      schedule(1+randomInt(9),async()=>{
        if(a.isolated||fate===0)return fail('timeout')
        if(fate===1)return fail('busy')
        const push=m.op==='push'
        const reply=push?await commit(a,m):await read(a,m)
        if(push&&fate===2)assert.deepEqual(await commit(a,m),reply)
        if(push&&fate===3){
          // This group must roll back even its valid first member.
          await assert.rejects(server.append(a.room.name,[
            ['poison-'+a.name+'-'+m.id,Buffer.of(1)],[a.name+'-'+m.id,Buffer.of(254)]
          ]),/conflict/)
          hit('conflictRollbacks')
        }
        schedule(1+randomInt(15),()=>{
          log(a.name,'deliver',reply.op,reply.seq??reply.next)
          if(a.isolated||fate===4)return fail(push?'lostReceipt':'lostPage')
          if(fate===5&&push){hit('badReceipt');resolve({...reply,seq:'0'});return}
          if(fate===6&&!push&&reply.deltas.length){
            a.replica.db.exec("CREATE TEMP TRIGGER fail_cursor BEFORE UPDATE ON state BEGIN SELECT RAISE(ABORT,'fault-disk'); END")
            hit('diskAborts')
          }
          if(push)a.confirmed.add(m.id)
          resolve(reply)
        })
      })
    })
  }
  function start(a){
    if(a.running||a.isolated)return
    a.running=true
    const session={binding:a.name,request:m=>rpc(a,m),send:m=>{
      assert.equal(m.op,'applied')
      assert.equal(m.next,a.replica.cursor())
      check(a)
    }}
    a.task=a.replica.sync(session).then(()=>{a.running=false;check(a)},e=>{
      if(!['lostReceipt','lostPage','busy','timeout','invalid receipt','fault-disk'].includes(e.message))throw e
      a.replica.close()
      a.replica=a.open()
      hit('clientRestarts')
      check(a)
      a.running=false
    }).catch(e=>{a.failed=e})
  }
  async function drain(){
    while(events.length){
      assert.ok(++steps<20000,'progress bound exceeded')
      events.sort((a,b)=>a.at-b.at||a.order-b.order)
      const event=events.shift()
      now=event.at
      await event.fn()
      // Drain async continuations before making the next scheduling choice.
      await Promise.resolve()
      await Promise.resolve()
      for(const a of actors)if(a.failed)throw a.failed
    }
    for(const a of actors){
      assert.equal(a.running,false,'actor blocked without a pending delivery')
      await a.task
      if(a.failed)throw a.failed
      check(a)
    }
  }
  try{
    server=await Rooms.open(path,2)
    // Mix the first few draws so adjacent seeds exercise different populations.
    for(let i=0;i<8;i++)randomInt(256)
    const count=4+randomInt(6)
    hit('actors'+count)
    for(let i=0;i<count;i++){
      const name='actor'+i,topic='topic'+(i%2)
      if(!rooms.has(topic))rooms.set(topic,{name:topic,log:[],ids:new Map()})
      const a={name,room:rooms.get(topic),issued:new Map(),confirmed:new Set(),seen:0,running:false}
      a.open=()=>new Replica(join(dir,name+'.db'),name,()=>String(a.issued.size+1))
      a.replica=a.open()
      actors.push(a)
      for(let j=0;j<10;j++)schedule(randomInt(160),()=>{
        const bytes=Buffer.from(name+'-'+a.issued.size+'-'+randomInt(65536))
        const id=a.replica.enqueue(bytes)
        a.issued.set(id,bytes.toString('base64'))
        log(name,'enqueue',id)
        hit('enqueued')
        start(a)
      })
      for(let j=0;j<16;j++)schedule(j*12+randomInt(10),()=>start(a))
      schedule(30+randomInt(40),()=>{a.isolated=true;log(name,'partition');hit('partitions')})
      schedule(95+randomInt(40),()=>{a.isolated=false;log(name,'heal');start(a)})
    }
    schedule(60+randomInt(50),async()=>{
      await server.close()
      server=await Rooms.open(path)
      hit('storeReopens');log('reopen')
    })
    workload=events.map(e=>e.order)
    if(keep){
      const ids=new Set(keep)
      for(let i=events.length-1;i>=0;i--)if(!ids.has(events[i].order))events.splice(i,1)
      // Healing must always release a partition, even if its scheduled heal
      // event was removed by minimization.
    }
    await drain()
    // Stop fault injection. Two fair passes suffice: drain sends, then catch up.
    faults=false
    for(const a of actors)a.isolated=false
    for(let pass=0;pass<2;pass++){for(const a of actors)start(a);await drain()}
    for(const a of actors){
      assert.equal(a.replica.outstanding(),0)
      assert.equal(a.seen,a.room.log.length)
      assert.equal(a.confirmed.size,a.issued.size)
    }
    for(const room of rooms.values()){
      const expected=actors.filter(a=>a.room===room).flatMap(a=>[...a.issued.values()])
      assert.deepEqual([...room.log].sort(),expected.sort())
    }
    hit('seeds')
    totals.events=(totals.events??0)+steps
    if(!probe&&process.env.TRACE)await writeFile(process.env.TRACE,JSON.stringify(trace))
    return createHash('sha256').update(JSON.stringify([trace,[...rooms.values()].map(r=>r.log)])).digest('hex')
  }catch(e){
    e.workload=workload
    if(probe)throw e
    await writeFile('failure-'+seed+'.json',JSON.stringify({seed,now,trace,error:e.stack},null,2))
    console.error('Replay with node lab/simulate.mjs '+seed+' 1')
    throw e
  }finally{
    for(const a of actors)a.replica.close()
    await server?.close()
    await rm(dir,{recursive:true,force:true})
  }
}
const digests=[]
function signature(error){
  return [error.code??error.name,error.operator??error.message,error.stack.split('\n').find(line=>line.includes('simulate.mjs:'))?.trim()].join('|')
}
for(let i=0;i<runs;i++){
  const seed=first+i
  const filter=process.env.REPLAY?JSON.parse(await readFile(process.env.REPLAY)):null
  if(filter)assert.equal(filter.seed,seed)
  try{digests.push(await run(seed,filter?.events))}
  catch(e){
    if(process.env.SHRINK==='1'&&!filter&&e.workload?.length){
      const {shrink}=await import('./shrink.mjs')
      const reduced=await shrink(e.workload,signature(e),async ids=>{
        try{await run(seed,ids,true)}catch(candidate){return signature(candidate)}
      })
      await writeFile('minimal-'+seed+'.json',JSON.stringify({seed,...reduced},null,2))
    }
    throw e
  }
}
console.log(JSON.stringify({first,runs,totals,digests}))
