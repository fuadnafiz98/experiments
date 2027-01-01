import {test} from 'node:test'
import assert from 'node:assert/strict'
import {mkdtempSync,readdirSync,readFileSync,rmSync,writeFileSync} from 'node:fs'
import {tmpdir} from 'node:os'
import {join} from 'node:path'
import {setTimeout as sleep} from 'node:timers/promises'
import https from 'node:https'
import {gunzipSync} from 'node:zlib'
import {WebSocket} from 'ws'
import {credential,fixture} from './fixture.mjs'
import {digest} from './gateway.mjs'
import {snapshots} from './snapshots.mjs'
import {Stage} from './stage.mjs'

const b64=value=>Buffer.from(typeof value==='string'?value:JSON.stringify(value)).toString('base64')
const until=async(ok,why)=>{for(let i=0;i<500;i++){if(ok())return;await sleep(10)}assert.fail(why)}
async function client(t,f,actor,room='chat'){
  const ws=new WebSocket(f.url+'/v1/'+room,{ca:f.ca,headers:{Authorization:'Bearer '+actor.token}}),got=[]
  ws.on('error',()=>{});ws.on('message',data=>got.push(JSON.parse(data)));t.after(()=>ws.terminate())
  await until(()=>got.length,'hello')
  const say=body=>ws.send(JSON.stringify({v:1,room,g:got[0].g,...body}))
  const reply=async(id,body)=>{const from=got.length;say({id,...body});await until(()=>got.slice(from).some(m=>m.id===id),'reply '+id);return got.slice(from).find(m=>m.id===id)}
  return {ws,got,say,reply}
}
const edit=(id,data=id)=>({id,data:b64(data)})

test('a room counts who is in it and shows server values to those who ask',async t=>{
  const actors=[credential('ann'),credential('bob'),credential('cat',['chat'],'two')]
  const f=await fixture(actors,{stageEvery:20});t.after(()=>f.close())
  f.app.stage('one','chat',{price:1,gone:true})
  const a=await client(t,f,actors[0]);assert.equal(a.got[0].stage,true)
  a.say({op:'watch'});await until(()=>a.got.length>1,'picture')
  assert.deepEqual(a.got[1],{v:1,room:'chat',g:a.got[0].g,op:'stage',all:true,people:{connections:1,users:1,joined:1,left:0},values:{price:1,gone:true}})
  const b=await client(t,f,actors[1]),again=await client(t,f,actors[1]),other=await client(t,f,actors[2])
  other.say({op:'watch'})
  const last=()=>a.got.findLast(m=>m.people)?.people
  await until(()=>last().connections===3,'three tabs');assert.equal(last().users,2)
  f.app.stage('one','chat',{price:2,gone:undefined});f.app.stage('one','chat',{price:3})
  await until(()=>a.got.at(-1).values?.price===3,'latest value')
  assert.equal(a.got.at(-1).values.gone,null)
  assert.equal(a.got.some(m=>m.values?.price===2),false)
  again.ws.close();await until(()=>last().connections===2,'one tab closed');assert.equal(last().users,2)
  b.ws.close();await until(()=>last().users===1,'bob left');assert.deepEqual(last(),{connections:1,users:1,joined:3,left:2})
  assert.equal(b.got.some(m=>m.op==='stage'),false)
  await until(()=>other.got.length>1,'other tenant');assert.deepEqual(other.got[1].values,{})
  assert.deepEqual(f.app.people('one','nowhere'),{connections:0,users:0,joined:0,left:0})
  other.ws.close();await until(()=>f.app.stats().stages===1,'empty room is forgotten')
})
test('a slow watcher skips updates and then gets the whole picture',()=>{
  let run,time=0
  const stage=new Stage({frame:m=>m,wrap:m=>m,every:100,now:()=>time,later:f=>{run=f;return 1},cancel(){}})
  const step=()=>{time+=100;const f=run;run=undefined;f()}
  const member=()=>{const m={open:true,got:[],write(p){if(m.open)m.got.push(p);return m.open}};return m}
  const quick=member(),slow=member()
  stage.join('a');stage.join('b');stage.watch(quick);stage.watch(slow);step()
  slow.open=false
  stage.set({n:1,old:1});step();stage.set({n:2,old:undefined});step()
  slow.open=true;step()
  assert.deepEqual(quick.got.slice(-2).map(m=>m.values),[{n:1,old:1},{n:2,old:null}])
  assert.equal(slow.got.at(-1).all,true);assert.deepEqual(slow.got.at(-1).values,{n:2})
  assert.equal(slow.got.length,3);assert.equal(run,undefined)
  stage.leave('a',quick);stage.leave('b',slow);assert.equal(stage.idle,false)
  stage.set({n:undefined});assert.equal(stage.idle,true)
})
test('a batch gets one answer, keeps its order and can be sent again',async t=>{
  const actors=[credential('ann'),credential('guest',['chat'],'one',false)]
  const f=await fixture(actors,{gather:true});t.after(()=>f.close())
  const a=await client(t,f,actors[0]);assert.equal(a.got[0].batch,32)
  const batch={op:'push',...edit('1'),more:[edit('2'),edit('3')]}
  assert.deepEqual((await a.reply('1',batch)).seqs,['1','2','3'])
  assert.deepEqual((await a.reply('1',{...batch,more:[...batch.more,edit('4')]})).seqs,['1','2','3','4'])
  assert.deepEqual(await a.reply('1',{...batch,more:[edit('2','other'),edit('5')]}).then(m=>[m.op,m.error]),['error','conflict'])
  const room=digest(JSON.stringify(['one','chat']))
  assert.equal((await f.store.pull(room)).deltas.length,4,'nothing after a refused edit is saved')
  const {appendRooms}=f.store
  let calls=0
  f.store.appendRooms=(...args)=>++calls===1?Promise.reject(Error('storage error')):appendRooms.apply(f.store,args)
  const many={op:'push',...edit('m0'),more:Array.from({length:31},(_,i)=>edit('m'+(i+1)))}
  assert.equal((await a.reply('m0',many)).error,'unavailable')
  assert.equal((await a.reply('m0',many)).seqs.length,32)
  assert.deepEqual((await f.store.pull(room)).deltas.slice(4).map(String),Array.from({length:32},(_,i)=>'m'+i))
  const guest=await client(t,f,actors[1]);assert.equal((await guest.reply('1',batch)).error,'forbidden')
  for(const more of [[],[edit('1')],Array.from({length:32},(_,i)=>edit('x'+i)),[{id:'9'}]]){
    const bad=await client(t,f,actors[0]);bad.say({...batch,more});await until(()=>bad.ws.readyState===WebSocket.CLOSED,'refused')
  }
})
test('a long room opens from a snapshot that survives a restart',async t=>{
  const dir=mkdtempSync(join(tmpdir(),'snapshots-'));t.after(()=>rmSync(dir,{recursive:true}))
  const rules={schema:'sum-1',initial:{sum:0,ids:0},reduce:(s,a)=>{if(a.bad)throw Error('bad');return {sum:s.sum+a.add,ids:s.ids+1}}}
  const actor=credential('ann'),room=digest(JSON.stringify(['one','chat']))
  const make=store=>snapshots({store,dir,reducer:topic=>topic===room?rules:undefined,behind:20,every:50})
  let made
  const lazy={schema:t=>made.schema(t),read:(...a)=>made.read(...a),get counters(){return made.counters},behind:20n}
  const f=await fixture([actor],{snapshots:lazy});t.after(()=>f.close());made=make(f.store)
  const row=(i,action)=>['k'+i,Buffer.from(JSON.stringify({id:'k'+i,action}))]
  await f.store.append(room,[...Array.from({length:100},(_,i)=>row(i,{add:i,pad:'x'.repeat(60)})),['junk',Buffer.from('not json')],row('x',{bad:1}),row('y',{add:1000})])
  const a=await client(t,f,actor);assert.equal(a.got[0].schema,'sum-1')
  const ask=async(id,after='0',schema='sum-1')=>{const p=await a.reply(id,{op:'pull',after,...schema&&{schema}});a.say({op:'applied',next:p.next});return p}
  const page=await ask('p1');assert.deepEqual([page.state,page.next,page.head,page.deltas],[{sum:5950,ids:101},'103','103',[]])
  assert.equal((await ask('p2','0',null)).state,undefined)
  assert.equal((await ask('p3','0','sum-0')).state,undefined)
  assert.equal((await ask('p4','95')).deltas.length,8)
  await until(()=>readdirSync(dir).some(n=>n.endsWith('.json')),'file')
  made=make(f.store);assert.deepEqual((await ask('p5')).state,{sum:5950,ids:101})
  assert.equal(made.counters.snapshotEdits,0,'read from the file')
  const path=join(dir,readdirSync(dir).find(n=>n.endsWith('.json')))
  for(const text of ['{',JSON.stringify({...JSON.parse(readFileSync(path)),g:'0'.repeat(32),state:{sum:-1,ids:0}})]){
    writeFileSync(path,text);made=make(f.store);assert.equal((await ask('q'+text.length)).state.sum,5950)
  }
})
test('a state of its own is changed in place, packed for the wire and measured in bytes',async t=>{
  const dir=mkdtempSync(join(tmpdir(),'snapshots-'));t.after(()=>rmSync(dir,{recursive:true}))
  const rules={schema:'set-1',begin:()=>new Set(),reduce:(s,a)=>s.add(a.add),pack:s=>[...s],unpack:list=>new Set(list)}
  const actor=credential('ann'),room=digest(JSON.stringify(['one','chat']))
  const f=await fixture([actor]);t.after(()=>f.close())
  const row=i=>['k'+i,Buffer.from(JSON.stringify({id:'k'+i,action:{add:'é'+i%10}}))]
  await f.store.append(room,Array.from({length:120},(_,i)=>row(i)))
  const make=limit=>snapshots({store:f.store,dir,reducer:()=>rules,behind:20,every:50,limit})
  const all=Array.from({length:10},(_,i)=>'é'+i),size=Buffer.byteLength(JSON.stringify(all))
  let made=make(size);const first=await made.read(room,'set-1','g',120n)
  assert.deepEqual([JSON.parse(first.text),first.seq],[all,120n])
  await until(()=>readdirSync(dir).some(n=>n.endsWith('.json')),'file')
  assert.equal(await make(size-1).read(room,'set-1','g',120n),undefined)
  await f.store.append(room,Array.from({length:30},(_,i)=>row(200+i)))
  const both=await Promise.all([made.read(room,'set-1','g',150n),made.read(room,'set-1','g',120n)])
  assert.deepEqual(both.map(x=>x.seq),[150n,150n])
  const edits=made.counters.snapshotEdits;await made.read(room,'set-1','g',120n)
  assert.equal(made.counters.snapshotEdits,edits,'an older head does not start over')
  made=make(size);assert.deepEqual(JSON.parse((await made.read(room,'set-1','g',150n)).text),all)
  assert.equal(made.counters.snapshotEdits,30)
})
test('a reader that can fetch gets a state of any size over HTTP, and the pieces it left behind',async t=>{
  const dir=mkdtempSync(join(tmpdir(),'snapshots-'));t.after(()=>rmSync(dir,{recursive:true}))
  // Keeps the last ten to nineteen edits and leaves the older ones behind in pieces of ten.
  const rules={schema:'tail-1',begin:()=>({last:[],gone:0}),parted:(s,name)=>/^\d+$/.test(name)&&Number(name)<s.gone/10,
    reduce(s,a,id,put){s.last.push(a);if(s.last.length===20){put?.(String(s.gone/10),s.last.splice(0,10).map(x=>x.n));s.gone+=10}return s}}
  const actor=credential('ann'),stranger=credential('eve',['other']),room=digest(JSON.stringify(['one','chat']))
  const make=store=>snapshots({store,dir,reducer:topic=>topic===room?rules:undefined,behind:20,every:50})
  let made
  const lazy={schema:t=>made.schema(t),read:(...a)=>made.read(...a),state:(...a)=>made.state(...a),part:(...a)=>made.part(...a),get counters(){return made.counters},behind:20n}
  const f=await fixture([actor,stranger],{snapshots:lazy});t.after(()=>f.close());made=make(f.store)
  const row=i=>['k'+i,Buffer.from(JSON.stringify({id:'k'+i,action:{n:i,pad:'é'.repeat(9000)}}))]
  for(let i=0;i<95;i+=5)await f.store.append(room,Array.from({length:5},(_,j)=>row(i+j)))
  const get=(query,headers={Authorization:'Bearer '+actor.token})=>new Promise((resolve,reject)=>{
    https.get(f.url.replace('wss:','https:')+'/v1/chat?'+query,{ca:f.ca,headers},res=>{
      const parts=[];res.on('data',part=>parts.push(part))
      res.on('end',()=>{
        const raw=Buffer.concat(parts),body=res.headers['content-encoding']==='gzip'?gunzipSync(raw):raw
        resolve({status:res.statusCode,headers:res.headers,bytes:raw.length,json:res.statusCode===200?JSON.parse(body):undefined})
      })
    }).on('error',reject)
  })
  const a=await client(t,f,actor);assert.equal(a.got[0].fetch,true)
  const far=await a.reply('p1',{op:'pull',after:'0',schema:'tail-1',fetch:true})
  assert.deepEqual([far.fetch,far.next,far.head,far.deltas],[true,'0','95',[]])
  // Nothing was sent to apply, so the next request is not refused as busy.
  const old=await a.reply('p2',{op:'pull',after:'0',schema:'tail-1'})
  assert.ok(old.state===undefined&&old.deltas.length>0,'too large for one message, so a reader that cannot fetch gets the history')
  a.say({op:'applied',next:old.next})
  const state=await get('state=tail-1&head=95')
  assert.equal(state.status,200);assert.equal(state.headers['cache-control'],'no-store')
  assert.deepEqual([state.json.g,state.json.seq,state.json.state.gone,state.json.state.last.map(x=>x.n)],[a.got[0].g,'95',80,[80,81,82,83,84,85,86,87,88,89,90,91,92,93,94]])
  assert.ok(state.bytes>196608,'larger than any one socket message')
  const small=await get('state=tail-1&head=95',{Authorization:'Bearer '+actor.token,'Accept-Encoding':'gzip'})
  assert.deepEqual(small.json,state.json);assert.ok(small.bytes<state.bytes/20)
  // A few large edits are far behind too, though fewer than twenty.
  const near=await a.reply('p3',{op:'pull',after:'78',schema:'tail-1',fetch:true});assert.equal(near.fetch,true)
  const next=await a.reply('p4',{op:'pull',after:'93',schema:'tail-1',fetch:true});assert.deepEqual([next.fetch,next.deltas.length],[undefined,1])
  a.say({op:'applied',next:next.next})
  const piece=await get('state=tail-1&part=3&g='+a.got[0].g)
  assert.deepEqual(piece.json,[30,31,32,33,34,35,36,37,38,39]);assert.match(piece.headers['cache-control'],/immutable/)
  const pressed=await get('state=tail-1&part=3&g='+a.got[0].g,{Authorization:'Bearer '+actor.token,'Accept-Encoding':'gzip'})
  assert.deepEqual([pressed.json,pressed.headers['content-encoding']],[piece.json,'gzip'])
  for(const query of ['state=tail-1&part=8&g='+a.got[0].g,'state=tail-1&part=3&g='+'0'.repeat(32),'state=tail-1&part=..%2F3&g='+a.got[0].g,'state=tail-0'])
    assert.equal((await get(query)).status,404,query)
  assert.equal((await get('state=tail-1',{})).status,403)
  assert.equal((await get('state=tail-1',{Authorization:'Bearer '+stranger.token})).status,403)
  // A power cut may leave a piece half written. The history has it, so it is made again.
  const pieces=join(dir,readdirSync(dir).find(n=>n.endsWith('.parts')),a.got[0].g)
  for(const text of ['','[30,31'])
    {writeFileSync(join(pieces,'3.json'),text);made=make(f.store);assert.deepEqual((await get('state=tail-1&part=3&g='+a.got[0].g)).json,piece.json)}
  await get('state=tail-1&head=95')
  // The state asked again while nothing changed is not folded or packed again.
  const edits=made.counters.snapshotEdits;await get('state=tail-1&head=95');assert.equal(made.counters.snapshotEdits,edits)
  await f.store.append(room,[row(95),row(96)])
  assert.equal((await get('state=tail-1&head=97')).json.seq,'95','two edits behind is near enough')
  await sleep(300);assert.equal((await get('state=tail-1')).json.seq,'97')
  // After a restart that lost the pieces, the history makes them again.
  await until(()=>readdirSync(dir).some(n=>n.endsWith('.json')),'file')
  for(const name of readdirSync(dir))if(name.endsWith('.parts'))rmSync(join(dir,name),{recursive:true})
  made=make(f.store)
  assert.deepEqual((await get('state=tail-1&part=0&g='+a.got[0].g)).json,[0,1,2,3,4,5,6,7,8,9])
  assert.deepEqual((await get('state=tail-1&part=7&g='+a.got[0].g)).json,[70,71,72,73,74,75,76,77,78,79])
  assert.equal((await get('state=tail-1')).json.state.gone,80)
})
test('one credential can be added and removed on its own',async t=>{
  const ann=credential('ann'),bob=credential('bob'),f=await fixture([ann]);t.after(()=>f.close())
  f.app.grant(bob.entry);assert.throws(()=>f.app.grant(bob.entry))
  const a=await client(t,f,ann),b=await client(t,f,bob)
  f.app.revoke(bob.entry.hash);await until(()=>b.ws.readyState===WebSocket.CLOSED,'revoked')
  assert.equal(a.ws.readyState,WebSocket.OPEN)
})
