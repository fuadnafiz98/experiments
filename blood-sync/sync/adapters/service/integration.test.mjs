import {test} from 'node:test'
import assert from 'node:assert/strict'
import {once} from 'node:events'
import {join} from 'node:path'
import {setTimeout as sleep} from 'node:timers/promises'
import {fixture,credential} from './fixture.mjs'
import {digest,gateway} from './gateway.mjs'
import {Session,Replica} from './client.mjs'
import {changes,unpack} from '../rooms.mjs'
import {Viewer,Broadcast,Cadence,Predictor} from '../motion.mjs'
import {WebSocket} from 'ws'
import * as Y from 'yjs'

async function setup(t,opts){
  const actors=[credential('alice'),credential('bob'),credential('alice',['chat'],'two'),credential('guest',['chat'],'one',false)]
  const f=await fixture(actors,opts)
  const sessions=new Set()
  async function connect(i,extra={}){
    const s=await Session.connect({url:f.url,ca:f.ca,room:'chat',token:actors[i].token,...extra})
    sessions.add(s);return s
  }
  t.after(async()=>{for(const s of sessions)s.close();await f.close()})
  return {...f,actors,connect}
}
const push=(s,id,data)=>s.request({op:'push',id,data:Buffer.from(data).toString('base64')})
const pull=async (s,after='0')=>{
  const p=await s.request({op:'pull',after})
  s.send({op:'applied',next:p.next})
  return p
}
test('TLS binding, role enforcement, tenant isolation, duplicate keys and revocation',async t=>{
  const {connect,actors,app}=await setup(t)
  await assert.rejects(connect(0,{token:'invalid'}),/denied/)
  await assert.rejects(connect(0,{room:'secret'}),/denied/)
  const [a,b,x,r]=await Promise.all([0,1,2,3].map(i=>connect(i)))
  assert.equal((await push(a,'1','a')).seq,'1')
  assert.equal((await push(b,'1','b')).seq,'2')
  assert.equal((await push(a,'1','a')).replayed,true)
  await assert.rejects(push(a,'1','bad'),/conflict/)
  await assert.rejects(push(r,'2','bad'),/forbidden/)
  assert.equal((await pull(x)).next,'0')
  assert.equal((await pull(r)).next,'2')
  const gone=once(b,'offline')
  app.reload(actors.filter((_,i)=>i!==1).map(a=>a.entry))
  await gone
  await assert.rejects(connect(1),/denied/)
  assert.equal(app.stats().revoked,1)
  const closed=once(x,'offline')
  x.ws.send(JSON.stringify({...x.base,g:'old',op:'pull',id:'1',after:'0'}))
  await closed
})
test('restart after a lost receipt and rolled-back local page, reverse reconnect, generation mismatch',async t=>{
  const {connect,dir,app}=await setup(t)
  let a=await connect(0),b=await connect(1)
  const path=join(dir,'a.db'),key=a.binding
  let ra=new Replica(path,key)
  const rb=new Replica(join(dir,'b.db'),b.binding)
  t.after(()=>{ra.close();rb.close()})
  a.close();b.close()
  const msg=Buffer.alloc(3100,1),id=ra.enqueue(msg)
  rb.enqueue(Buffer.alloc(3100,2))
  b=await connect(1);await rb.sync(b)
  a=await connect(0)
  // Simulate process death after server commit, before outbox deletion.
  await push(a,id,msg);a.close();ra.close()
  ra=new Replica(path,key)
  assert.equal(ra.outstanding(),1)
  assert.throws(()=>ra.apply({op:'page',after:'0',head:'2',next:'2',deltas:['AQ==','bad']}))
  assert.equal(ra.cursor(),'0')
  assert.equal([...ra.values()].length,0)
  a=await connect(0);await ra.sync(a);await rb.sync(b)
  assert.equal(ra.cursor(),'2');assert.equal(ra.outstanding(),0)
  assert.equal(app.stats().replayed,1)
  assert.deepEqual([...ra.values()],[...rb.values()])
  assert.equal(app.stats().pulled,4)
  assert.throws(()=>new Replica(path,key+'changed'),/resync/)
  const other=await connect(2)
  ra.enqueue(Buffer.of(9))
  await assert.rejects(ra.sync(other),/resync/)
  assert.equal(ra.outstanding(),1)
})
test('overlapping Yjs changes, binary presence and prediction across TLS',async t=>{
  const {connect,dir}=await setup(t)
  const a=await connect(0),b=await connect(1)
  const seed=new Y.Doc();seed.getText().insert(0,'edit')
  const baseline=changes(seed),known=Y.encodeStateVector(seed)
  const x=new Replica(join(dir,'x'),a.binding),y=new Replica(join(dir,'y'),b.binding)
  t.after(()=>{x.close();y.close()})
  x.enqueue(baseline)
  for(const [db,label] of [[x,'red'],[y,'blue']]){
    const doc=new Y.Doc()
    Y.applyUpdate(doc,unpack(baseline))
    doc.getText().delete(0,4);doc.getText().insert(0,label)
    db.enqueue(changes(doc,known))
  }
  await y.sync(b);await x.sync(a);await y.sync(b)
  const text=x.document().getText().toString()
  assert.equal(text,y.document().getText().toString())
  assert.ok(text.includes('red')&&text.includes('blue'))
  const cast=new Broadcast(),view=new Viewer(),p=new Predictor({x:0},(s,c)=>({x:s.x+c}))
  p.input(2);p.input(2)
  cast.publish(1,[{id:1,x:1,y:0}])
  const live=once(b,'live')
  cast.send({bufferedAmount:0,cadence:new Cadence(),send:bytes=>a.send({op:'live',data:Buffer.from(bytes).toString('base64')})},0)
  const [frame]=await live
  assert.equal(view.receive(Buffer.from(frame.data,'base64')),'applied')
  p.reconcile(1,1,view.players.get(1))
  assert.equal(p.state.x,3)
})
test('admission control, one outstanding page and resumed access',async t=>{
  const {connect,app}=await setup(t,{limit:66000})
  const a=await connect(0)
  await assert.rejects(push(a,'over',Buffer.alloc(65536+1)),/disconnected/)
  const b=await connect(1)
  const page=await b.request({op:'pull',after:'0'})
  await assert.rejects(push(b,'busy','b'),/busy/)
  b.send({op:'applied',next:page.next})
  await push(b,'retry','b')
  await sleep(20)
  assert.equal(app.stats().queued,0)
})
test('saturated queue rejects before storage',async t=>{
  const {connect,app}=await setup(t,{limit:2048})
  const a=await connect(0)
  await assert.rejects(push(a,'big',Buffer.alloc(3000)),/overload/)
  await push(a,'small','ok')
  assert.equal(app.stats().committed,1)
  assert.equal(app.stats().overload,1)
})
test('heartbeat scheduling releases closed sessions across reconnects',async t=>{
  const {connect,app}=await setup(t)
  const survivor=await connect(1)
  for(let i=0;i<20;i++){
    const s=await connect(0)
    const closed=once(s,'offline')
    s.close()
    await closed
  }
  for(let i=0;i<100&&app.stats().connections>1;i++)await sleep(5)
  assert.equal(app.stats().connections,1)
  assert.equal(app.stats().heartbeatPeers,1)
  assert.equal((await push(survivor,'1','still active')).seq,'1')
})
test('disk reserve can gate writes at dispatch without losing replay',async t=>{
  let blocked=false
  const {connect,app}=await setup(t,{writable:()=>!blocked,trace:m=>{if(m.stage==='admitted')blocked=true}})
  const s=await connect(0)
  await assert.rejects(push(s,'one','first'),/unavailable/)
  assert.equal(app.stats().queued,0)
  assert.equal((await pull(s)).head,'0')
})
test('bounded TCP admission rejects excess sockets and releases queued peers on drain',async()=>{
  const {admission}=await import('./admission.mjs')
  const {createConnection}=await import('node:net')
  const gate=admission(null,1,{queue:1,interval:60000})
  const sockets=[]
  let stopped=false
  try{
    gate.listener.listen(0,'127.0.0.1')
    await once(gate.listener,'listening')
    const port=gate.listener.address().port
    const dial=()=>{
      const s=createConnection({host:'127.0.0.1',port})
      sockets.push(s)
      return once(s,'close')
    }
    const a=dial()
    await dial()
    assert.equal(gate.stats().handshakeQueue,1)
    assert.equal(gate.stats().handshakeRejected,1)
    gate.stop();stopped=true
    await a
    assert.equal(gate.stats().handshakeQueue,0)
  }finally{if(!stopped)gate.stop();for(const s of sockets)s.destroy()}
})
test('shared commits and sliced notices never cross room bindings',async t=>{
  const actors=Array.from({length:8},(_,i)=>credential('u'+i,['r'+i]))
  const f=await fixture(actors)
  const clients=[]
  t.after(async()=>{for(const c of clients)c.close();await f.close()})
  for(const [i,a] of actors.entries()){
    clients.push(await Session.connect({url:f.url,ca:f.ca,room:'r'+i,token:a.token}))
  }
  const events=clients.map(()=>[])
  for(const [i,c] of clients.entries())c.on('event',e=>events[i].push(Buffer.from(e.data,'base64').toString()))
  for(let n=0;n<4;n++){
    const acks=await Promise.all(clients.map((c,i)=>push(c,String(n),i+'-'+n)))
    assert.ok(acks.every(a=>a.seq===String(n+1)))
  }
  for(let n=0;n<100&&events.some(e=>e.length!==4);n++)await sleep(5)
  for(const [i,msgs] of events.entries())assert.deepEqual(msgs,[0,1,2,3].map(n=>i+'-'+n))
  assert.equal(f.app.stats().noticeBytes,0)
  assert.equal(f.app.stats().noticePeers,0)
  assert.equal(f.app.stats().noticeOverflow,0)
})

test('concurrent replay isolates tenants and cursors and recovers after failure',async t=>{
  const {connect,store,app}=await setup(t)
  const peers=await Promise.all(Array.from({length:16},()=>connect(0)))
  const other=await connect(2)
  await push(peers[0],'a','one')
  await push(other,'b','two')
  const pages=await Promise.all([...peers.map(s=>pull(s)),pull(other)])
  for(const p of pages.slice(0,-1))assert.deepEqual(p.deltas,['b25l'])
  assert.deepEqual(pages.at(-1).deltas,['dHdv'])
  assert.ok(app.stats().sharedPulls>0)
  const read=store.pull.bind(store)
  store.pull=async()=>{throw Error('offline')}
  const errors=await Promise.allSettled(peers.map(s=>pull(s)))
  for(const e of errors)assert.equal(e.reason.message,'unavailable')
  assert.equal(app.stats().queued,0)
  store.pull=read
  const results=await Promise.all(peers.map((s,i)=>pull(s,String(i%2))))
  results.forEach((p,i)=>assert.equal(p.deltas.length,1-i%2))
})

test('a later pull cannot join an earlier snapshot after a commit',async t=>{
  const {connect,store}=await setup(t)
  const a=await connect(0),b=await connect(1)
  const read=store.pull.bind(store)
  const started=Promise.withResolvers(),release=Promise.withResolvers()
  store.pull=async(...args)=>{
    const snapshot=await read(...args)
    store.pull=read
    started.resolve()
    await release.promise
    return snapshot
  }
  const first=pull(a)
  await started.promise
  try{
    await push(b,'new','new')
    assert.equal((await pull(b)).next,'1')
  }finally{release.resolve()}
  assert.equal((await first).next,'0')
  assert.equal((await pull(a)).next,'1')
})

test('supervised SQLite keeps another shard online, replays a lost receipt and caps restarts',async t=>{
  const rooms=Array.from({length:64},(_,i)=>'shard'+i)
  const actor=credential('worker',rooms)
  const f=await fixture([actor])
  const clients=[]
  t.after(async()=>{for(const s of clients)s.close();await f.close()})
  const {store}=f
  store.supervise()
  for(const room of rooms){
    const s=await Session.connect({url:f.url,ca:f.ca,room,token:actor.token})
    clients.push(s)
    if(s.base.g!==clients[0].base.g)break
  }
  const a=clients[0],b=clients.at(-1)
  assert.notEqual(a.base.g,b.base.g)
  const i=store.generations.indexOf(a.base.g)
  assert.equal((await push(a,'edit','a')).seq,'1')
  for(let n=0;n<4;n++){
    const shard=store.shards[i]
    shard.proc.kill('SIGKILL')
    await shard.closed
    assert.equal(store.available(i),false)
    assert.equal((await push(b,'edit'+n,'b')).seq,String(n+1))
    if(n===3)break
    for(let k=0;k<200&&!store.available(i);k++)await sleep(10)
    assert.equal(store.available(i),true)
    assert.equal((await push(a,'edit','a')).replayed,true)
    assert.equal((await pull(a)).next,'1')
  }
  assert.equal(store.workers[i].restarts,3)
  assert.equal(store.workers[i].quarantined,true)
  assert.equal(store.serving,true)
  assert.equal(store.healthy,false)
})

test('opt-in backlog pages stay bounded and shrink near the live head',async t=>{
  const {connect}=await setup(t,{catchupBytes:16384})
  const [a,b]=await Promise.all([connect(0),connect(1)])
  for(let i=0;i<42;i++)await push(a,'edit'+i,Buffer.alloc(1000,i))
  const first=await pull(b)
  assert.equal(first.deltas.length,16)
  const next=await pull(b,first.next)
  assert.equal(next.deltas.length,4)
  assert.equal(next.next,'20')
  assert.equal(next.head,'42')
})

test('supervisor refuses a replacement with an unapproved generation',async t=>{
  const {store,dir}=await setup(t)
  const {writeFile}=await import('node:fs/promises')
  await writeFile(join(dir,'data','0.generation'),Buffer.from(store.generations[1],'hex'))
  store.supervise()
  const original=store.shards[0]
  original.proc.kill('SIGKILL')
  await original.closed
  for(let i=0;i<300&&!store.workers[0].quarantined;i++)await sleep(10)
  assert.equal(store.workers[0].quarantined,true)
  assert.equal(store.available(0),false)
  assert.equal(store.available(1),true)
  assert.equal(store.shards[0],original)
})

test('packed delivery keeps ordered frames and excludes late joiners',async t=>{
  const queue=[]
  const {connect,app}=await setup(t,{packed:true,combine:true,scheduler:{defer:fn=>queue.push(fn)}})
  const a=await connect(0),b=await connect(1)
  const seen=[],late=[]
  b.on('event',m=>seen.push(m.next))
  async function commit(id){
    const receipt=push(a,String(id),Buffer.alloc(256,id))
    for(let i=0;i<100&&!queue.some(fn=>fn.name!=='deliver');i++)await sleep(5)
    const at=queue.findIndex(fn=>fn.name!=='deliver')
    assert.ok(at>=0)
    await queue.splice(at,1)[0]()
    await receipt
  }
  await commit(1);await commit(2)
  assert.equal(app.stats().combined,1)
  const guest=await connect(3)
  guest.on('event',m=>late.push(m.next))
  await commit(3)
  const ready=once(guest,'event')
  while(queue.length)queue.shift()()
  await ready
  for(let i=0;i<100&&seen.length<3;i++)await sleep(5)
  assert.deepEqual(seen,['1','2','3'])
  assert.deepEqual(late,['3'])
  assert.equal(app.stats().notified,7)
  assert.equal(app.stats().noticeBytes,0)
})
test('a push window keeps order, bounds requests in flight and shares commits',async t=>{
  async function burst({url,ca,actors},n){
    const ws=new WebSocket(url+'/v1/chat',{ca,headers:{Authorization:'Bearer '+actors[0].token}})
    t.after(()=>ws.terminate())
    const {g}=JSON.parse((await once(ws,'message'))[0]),replies=[]
    const done=new Promise(resolve=>ws.on('message',raw=>{
      const m=JSON.parse(raw)
      if(m.op==='ack'||m.op==='error')replies.push([m.id,m.seq??m.error])
      if(replies.length===n)resolve()
    }))
    for(let i=1;i<=n;i++)ws.send(JSON.stringify({v:1,g,room:'chat',op:'push',id:'w'+i,data:Buffer.from(String(i)).toString('base64')}))
    await done
    return Object.fromEntries(replies)
  }
  assert.deepEqual(await burst(await setup(t),2),{w1:'1',w2:'busy'})
  const served=await setup(t,{window:4,gather:true,packed:true}),{app,store}=served
  assert.deepEqual(await burst(served,6),{w1:'1',w2:'2',w3:'3',w4:'4',w5:'busy',w6:'busy'})
  const page=await store.pull(digest(JSON.stringify(['one','chat'])))
  assert.deepEqual(page.deltas.map(String),['1','2','3','4'])
  assert.equal(app.stats().queued,0)
  assert.throws(()=>gateway({window:0,entries:[]}),/invalid push window/)
})
test('a short linger puts edits that arrive close together in one durable commit',async t=>{
  const {url,ca,actors,app,store}=await setup(t,{window:8,gather:true,linger:40})
  const ws=new WebSocket(url+'/v1/chat',{ca,headers:{Authorization:'Bearer '+actors[0].token}})
  t.after(()=>ws.terminate())
  const {g}=JSON.parse((await once(ws,'message'))[0]),acks=[]
  const done=new Promise(resolve=>ws.on('message',raw=>{const m=JSON.parse(raw);if(m.op==='ack'&&acks.push(m.seq)===5)resolve()}))
  for(let i=1;i<=5;i++){
    ws.send(JSON.stringify({v:1,g,room:'chat',op:'push',id:'l'+i,data:Buffer.from(String(i)).toString('base64')}))
    await sleep(3)
  }
  await done
  assert.deepEqual(acks,['1','2','3','4','5'])
  assert.equal(app.stats().sharedCommits,1)
  assert.deepEqual((await store.pull(digest(JSON.stringify(['one','chat'])))).deltas.map(String),['1','2','3','4','5'])
  assert.throws(()=>gateway({linger:5,entries:[]}),/invalid linger/)
  assert.throws(()=>gateway({gather:true,linger:51,entries:[]}),/invalid linger/)
})
test('an edge connection has the same checks, order and revocation as a socket',async t=>{
  const actors=[credential('alice'),credential('guest',['chat'],'one',false),credential('late')]
  const f=await fixture(actors,{gather:true,window:4,relayed:()=>true});t.after(()=>f.close())
  const open=(i,room='chat')=>{
    const got=[],state={closed:0},link=f.app.attach(actors[i].entry.hash,room,{reply:text=>got.push(JSON.parse(text)),close:()=>state.closed++})
    const ask=body=>f.app.receive(link,JSON.stringify({v:1,room,g:got[0].g,...body}))
    const until=async n=>{for(let k=0;k<300&&got.length<n;k++)await sleep(10);assert.equal(got.length,n)}
    return {link,got,state,ask,until}
  }
  assert.equal(f.app.attach('nobody','chat',{}),null);assert.equal(f.app.attach(actors[0].entry.hash,'secret',{}),null)
  const a=open(0),r=open(1);assert.equal(a.got[0].op,'hello')
  const data=Buffer.from('hi').toString('base64')
  a.ask({op:'push',id:'1',data});a.ask({op:'push',id:'2',data});await a.until(3)
  assert.deepEqual(a.got.slice(1).map(m=>[m.op,m.id,m.seq]),[['ack','1','1'],['ack','2','2']])
  a.ask({op:'push',id:'1',data});await a.until(4);assert.equal(a.got[3].replayed,true)
  r.ask({op:'push',id:'1',data});await r.until(2);assert.equal(r.got[1].error,'forbidden')
  r.ask({op:'pull',id:'p',after:'0'});await r.until(3);assert.equal(r.got[2].next,'2');assert.equal(r.got[2].deltas.length,2)
  const bad=open(0);f.app.receive(bad.link,'{');assert.equal(bad.state.closed,1)
  const live=open(0);live.ask({op:'live',data});assert.equal(live.state.closed,1)
  const gone=open(2);gone.link.detach();gone.ask({op:'push',id:'9',data});await sleep(30);assert.equal(gone.got.length,1)
  f.app.reload(actors.slice(1).map(x=>x.entry));assert.equal(a.state.closed,1);assert.equal(r.state.closed,0)
  assert.equal(f.app.stats().connections,1)
})
