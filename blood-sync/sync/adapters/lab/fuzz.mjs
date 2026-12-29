import assert from 'node:assert/strict'
import {Replica} from '../service/client.mjs'
import {binary} from '../service/gateway.mjs'
import {Grid,Viewer,encode} from '../motion.mjs'
import {pack,unpack} from '../rooms.mjs'
import {random} from './random.mjs'

const seed=Number(process.argv[2]??79),rounds=Number(process.argv[3]??1000),pick=random(seed)
const counts={}
function hit(name){counts[name]=(counts[name]??0)+1}
function reject(fn){assert.throws(fn);hit('invalidRejected')}
const page={op:'page',after:'0',head:'1',next:'1',deltas:['AQ==']}
const replica=new Replica(':memory:','test')
try{
  const id=replica.enqueue(Buffer.of(42))
  const good={op:'ack',id,seq:'1'}
  for(const bad of [{seq:'0'},{seq:'01'},{seq:null},{seq:'9223372036854775808'},{id:'other'},{op:'page'}]){
    await assert.rejects(replica.sync({binding:'test',request:async m=>{
      if(m.op==='pull')throw Error('unexpected pull after invalid ack')
      return {...good,...bad}
    }}),/receipt/)
    assert.equal(replica.outstanding(),1)
    hit('invalidReceipts')
  }
  for(const bad of [{after:'1',next:'2',head:'2'},{head:'0'},{head:'01'},{head:1},{head:'9223372036854775808'},
    {next:'01'},{next:1},{next:'2',head:'2'},{op:'ack'},{deltas:[],next:'0'}, {deltas:['AQ==','?'],next:'2',head:'2'}]){
    reject(()=>replica.apply({...page,...bad}))
    assert.equal(replica.cursor(),'0')
    assert.deepEqual([...replica.values()],[])
  }
  await assert.rejects(replica.sync({binding:'wrong'}),/resync/)
  const sends=[]
  await replica.sync({binding:'test',request:async m=>m.op==='push'?good:page,send:m=>sends.push(m)})
  assert.equal(replica.outstanding(),0)
  assert.deepEqual(sends,[{op:'applied',next:'1'}])
  assert.equal(replica.cursor(),'1')
  reject(()=>replica.apply(page))
  assert.deepEqual([...replica.values()].map(v=>[...v]),[[1]])
}finally{replica.close()}

const edge=new Grid(50)
edge.update({id:9,x:-32768,y:-32768})
assert.deepEqual(edge.nearby(-32768,-32768,0).map(p=>p.id),[9])
edge.update({id:8,x:-50,y:0})
edge.update({id:4,x:50,y:0})
assert.deepEqual(edge.nearby(0,0,50).map(p=>p.id),[4,8])
const unknown=pack(Buffer.alloc(256))
assert.equal(unknown[0],1)
unknown[0]=2
reject(()=>unpack(unknown))
const grid=new Grid(50),points=new Map()
for(const x of [true,null,NaN,32768,-32769,1.2])reject(()=>grid.update({id:0,x,y:0}))
for(const n of [1,2,63,64,65535,65536]){
  const buf=Buffer.alloc(n,255)
  assert.deepEqual(binary(buf.toString('base64')),buf)
  assert.deepEqual(unpack(pack(buf)),buf)
}
reject(()=>binary(Buffer.alloc(65537).toString('base64')))
reject(()=>binary(''))
reject(()=>binary('AR=='))
reject(()=>unpack(Buffer.of(2,1)))
reject(()=>pack(Buffer.alloc(1048577)))
for(let i=0;i<rounds;i++){
  try{
    const id=pick(64),x=pick(401)-200,y=pick(401)-200,p={id,x,y}
    if(pick(5)===0){grid.remove(id);points.delete(id)}else{grid.update(p);points.set(id,p)}
    const radius=pick(51),limit=pick(25)
    const expected=[...points.values()].map(q=>({...q,d:(q.x-x)**2+(q.y-y)**2})).filter(q=>q.d<=radius*radius)
      .sort((a,b)=>a.d-b.d||a.id-b.id).slice(0,limit)
    assert.deepEqual(grid.nearby(x,y,radius,limit),expected)
    hit('spatialQueries')
    const bytes=Buffer.from(Array.from({length:1+pick(256)},()=>pick(256)))
    assert.deepEqual(unpack(pack(bytes)),bytes)
    const b64=bytes.toString('base64')
    assert.deepEqual(binary(b64),bytes)
    reject(()=>binary(b64.slice(0,pick(b64.length))+'!'+b64))
    hit('codecs')
    const viewer=new Viewer(),first=encode(1,[p])
    assert.equal(viewer.receive(first),'applied')
    const next={id,x:x+pick(512)-256,y:y+pick(512)-256}
    const frame=encode(2,[next],viewer.base)
    const clone=frame.slice(),before=viewer.players
    clone[pick(clone.length)]^=1<<pick(8)
    let status
    try{status=viewer.receive(clone)}catch(e){assert.ok(e instanceof RangeError);status='rejected'}
    if(status==='applied'){
      assert.ok(viewer.tick>1)
      for(const q of viewer.players.values())assert.ok([q.x,q.y].every(v=>Number.isInteger(v)&&v>=-32768&&v<=32767))
    }else{
      assert.equal(viewer.tick,1)
      assert.equal(viewer.players,before)
    }
    hit('bitflip_'+status)
    const clean=new Viewer()
    clean.receive(first)
    reject(()=>clean.receive(frame.slice(0,pick(frame.length))))
    reject(()=>clean.receive(Uint8Array.from([...frame,1])))
    assert.equal(clean.tick,1)
    assert.equal(clean.receive(frame),'applied')
    assert.deepEqual(clean.players.get(id),next)
    assert.equal(clean.receive(frame),'stale')
    if(frame[11]===1)assert.equal(new Viewer().receive(frame),'resync')
    hit('motion')
  }catch(e){console.error({seed,iteration:i});throw e}
}


// Stateful page fuzzing: perturb one property, prove no partial page persisted,
// then apply the original data. Use a second generator so round counts can grow.
const choose=random(seed)
const mirror=new Replica(':memory:','pages')
try{
  const log=[]
  for(let i=0;i<Math.min(rounds,5000);i++){
    const after=String(log.length)
    const deltas=Array.from({length:1+choose(8)},()=>Buffer.of(choose(256),choose(256)).toString('base64'))
    const next=String(log.length+deltas.length)
    const valid={op:'page',after,next,head:next,deltas}
    const broken=structuredClone(valid)
    switch(choose(7)){
      case 0: broken.next=String(Number(next)+1);break
      case 1: broken.head=after;break
      case 2: broken.after='0'+after;break
      case 3: broken.deltas[choose(deltas.length)]='bad!';break
      case 4: broken.next='0'+next;break
      case 5: broken.deltas.pop();break
      case 6: broken.op='changed';break
    }
    reject(()=>mirror.apply(broken))
    assert.equal(mirror.cursor(),after)
    assert.equal(mirror.db.prepare('select count(*) n from log').get().n,log.length)
    mirror.apply(valid)
    log.push(...deltas)
    hit('validPagesAfterRejection')
  }
  assert.deepEqual([...mirror.values()].map(v=>Buffer.from(v).toString('base64')),log)
}finally{mirror.close()}
console.log(JSON.stringify({seed,rounds,counts}))
