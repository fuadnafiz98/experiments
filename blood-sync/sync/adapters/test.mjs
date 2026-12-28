import {test} from 'node:test'
import assert from 'node:assert/strict'
import {mkdtemp,rm,writeFile} from 'node:fs/promises'
import {tmpdir} from 'node:os'
import {join} from 'node:path'
import * as Y from 'yjs'
import {Rooms,changes,syncDoc,pack,unpack} from './rooms.mjs'
import {Grid,Cadence,Viewer,Predictor,Broadcast,encode} from './motion.mjs'

test('visibility across cell boundaries, motion and departure',()=>{
  const g=new Grid(50)
  for(let i=0;i<10000;i++)g.update({id:i,x:10*(i%100),y:10*Math.floor(i/100)})
  assert.equal(g.nearby(200,200).length,24)
  assert.deepEqual(g.nearby(49,10,2).map(p=>p.id),[105])
  g.update({id:105,x:-1,y:-1})
  assert.equal(g.nearby(49,10,2).length,0)
  assert.equal(g.nearby(-1,-1,0)[0].id,105)
  g.remove(105)
  assert.equal(g.nearby(-1,-1,0).length,0)
})

test('bandwidth cap, backpressure, gradual recovery and clock',()=>{
  const c=new Cadence(),link={bytesPerSec:8000,frameBytes:177,backlog:0,rttMs:400,loss:.05}
  assert.equal(c.feedback(link),5)
  assert.ok(c.due(0)&&!c.due(199)&&c.due(200))
  assert.equal(c.feedback({...link,backlog:4000}),0)
  assert.ok(!c.due(10000))
  for(let i=0;i<3;i++)c.feedback({...link,rttMs:20,loss:0})
  assert.equal(c.hz,5)
  assert.equal(c.feedback({...link,bytesPerSec:400}),1)
})

test('10k viewers share encoded bytes, drop a delta, replace membership and recover',()=>{
  const channel=new Broadcast(),view=new Viewer(),other=new Viewer()
  const a=Array.from({length:24},(_,id)=>({id,x:id,y:2}))
  channel.publish(1,a)
  let calls=0
  const send=frame=>{assert.equal(frame,channel.key);calls++}
  for(let i=0;i<10000;i++)channel.send({send,cadence:new Cadence(),bufferedAmount:0},0)
  assert.equal(calls,10000)
  assert.equal(channel.send({send,cadence:new Cadence(),bufferedAmount:4090},0),false)
  assert.equal(view.receive(channel.key),'applied')
  channel.publish(2,a)
  const lost=channel.latest
  channel.publish(3,a.slice(1).map(p=>({...p,x:p.x+2})))
  assert.equal(other.receive(channel.latest),'resync')
  assert.equal(view.receive(channel.latest),'applied')
  assert.equal(view.players.size,23)
  assert.equal(view.players.get(5).x,7)
  assert.equal(view.receive(lost),'stale')
  assert.throws(()=>view.receive(encode(4,a).slice(0,-1)))
  assert.equal(view.tick,3)
  channel.publish(21,a)
  assert.equal(other.receive(channel.latest),'applied')
  assert.equal(other.players.size,24)
})

test('predict then replay only unacknowledged movement',()=>{
  const p=new Predictor({x:0},(s,input)=>({x:s.x+input.dx}))
  p.input({dx:4});p.input({dx:2})
  assert.equal(p.state.x,6)
  assert.ok(p.reconcile(4,1,{x:3}))
  assert.equal(p.state.x,5)
  assert.equal(p.reconcile(2,0,{x:0}),false)
  assert.equal(p.reconcile(5,2,{x:5}),true)
  assert.equal(p.pending.length,0)
  assert.throws(()=>p.reconcile(6,5,{x:9}))
})

test('compression framing, bounded decompression and malformed data',()=>{
  const raw=Buffer.alloc(50000,7)
  assert.ok(pack(raw).length<raw.length)
  assert.deepEqual(unpack(pack(raw)),raw)
  assert.throws(()=>pack(Buffer.alloc(1048577)))
  assert.throws(()=>unpack(Buffer.of(3)))
  assert.throws(()=>unpack(Buffer.of(1,2)))
})

test('parallel shards, stable routing, replay, conflict rollback, pages and stale generations',async t=>{
  const dir=await mkdtemp(join(tmpdir(),'sync-test-')),path=join(dir,'rooms')
  let store=await Rooms.open(path,2)
  t.after(async()=>{await store.close();await rm(dir,{recursive:true})})
  const rooms=['a']
  for(let i=0;rooms.length<2;i++)if(store.route('r'+i)!==store.route('a'))rooms.push('r'+i)
  const entries=[['a',Buffer.alloc(60000,1)],['b',Buffer.alloc(60000,2)]]
  await Promise.all(rooms.map(r=>store.append(r,entries)))
  await assert.rejects(store.append('a',[['c',Buffer.of(1)],['b',Buffer.of(2)]]),/conflict/)
  const before=store.generations
  await store.close()
  store=await Rooms.open(path)
  assert.deepEqual(store.generations,before)
  for(const r of rooms){
    const first=await store.pull(r)
    assert.equal(first.next,1n)
    assert.equal(first.head,2n)
    const second=await store.pull(r,1n)
    assert.deepEqual(second.deltas[0],entries[1][1])
    assert.ok((await store.append(r,entries)).every(ack=>ack.replayed))
  }
  await store.close()
  await writeFile(join(path,'0.generation'),Buffer.alloc(16))
  await assert.rejects(Rooms.open(path),/worker stopped/)
})

test('concurrent Yjs edits to the same selection converge across two SQLite shards',async t=>{
  const dir=await mkdtemp(join(tmpdir(),'sync-doc-'))
  const store=await Rooms.open(join(dir,'shards'),2)
  t.after(async()=>{await store.close();await rm(dir,{recursive:true})})
  const seed=new Y.Doc()
  seed.getText().insert(0,'The old house')
  const baseline=changes(seed),known=Y.encodeStateVector(seed)
  const updates=[]
  for(const color of ['red','blue','green']){
    const user=new Y.Doc()
    Y.applyUpdate(user,unpack(baseline))
    user.transact(()=>{user.getText().delete(4,3);user.getText().insert(4,color)})
    updates.push([color,changes(user,known)])
  }
  await store.append('house',[['seed',baseline],...updates])
  await store.append('house',updates)
  const a=new Y.Doc(),b=new Y.Doc()
  for(const [,change] of updates.reverse())Y.applyUpdate(b,unpack(change))
  Y.applyUpdate(b,unpack(baseline))
  assert.equal(await syncDoc(store,'house',a),4n)
  assert.equal(await syncDoc(store,'house',b),4n)
  assert.equal(a.getText().toString(),b.getText().toString())
  for(const [color] of updates)assert.ok(a.getText().toString().includes(color))
  assert.ok(!a.getText().toString().includes('old'))
})
test('shared SQLite commit keeps independent room heads and rolls back all keys on conflict',async t=>{
  const dir=await mkdtemp(join(tmpdir(),'sync-group-'))
  const store=await Rooms.open(join(dir,'shards'),2)
  t.after(async()=>{await store.close();await rm(dir,{recursive:true})})
  let same,other
  for(let n=0;!same||!other;n++){
    if(store.route('r'+n)===store.route('a'))same='r'+n
    else other='r'+n
  }
  const a=['a','k',Buffer.of(1)],b=[same,'k',Buffer.of(2)]
  await assert.rejects(store.appendRooms([a,[other,'k',Buffer.of(3)]]),/cross-shard/)
  const result=await store.appendRooms([a,b,a,['a','next',Buffer.of(4)]])
  assert.deepEqual(result.map(r=>[r.seq,r.replayed]),[[1n,false],[1n,false],[1n,true],[2n,false]])
  await assert.rejects(store.appendRooms([['a','third',Buffer.of(3)],[same,'k',Buffer.of(5)]]),/conflict/)
  assert.equal((await store.pull('a')).head,2n)
  assert.deepEqual((await store.pull(same)).deltas,[b[2]])
})
