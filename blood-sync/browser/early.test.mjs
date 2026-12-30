import {test,before,after} from 'node:test'
import assert from 'node:assert/strict'
import {createServer} from 'node:http'
import {readFileSync,mkdtempSync,rmSync} from 'node:fs'
import {createRequire} from 'node:module'
import {spawn} from 'node:child_process'
import {createInterface} from 'node:readline'
import {once} from 'node:events'
import {setTimeout as sleep} from 'node:timers/promises'
import {fixture,credential} from '../sync/adapters/service/fixture.mjs'
const load=createRequire(new URL('../pixelroom/',import.meta.url)),{chromium}=load('playwright-core'),{WebSocket,WebSocketServer}=load('ws')
const lab=new URL('../sync/adapters/lab/edge/',import.meta.url).pathname
const script=`import {createReplica} from '/sdk.js'
window.open_=(path,room,early,key)=>{
  const states=window.states=[]
  const r=window.replica=createReplica({endpoint:path,room,key,early,initial:[],reduce:(s,a)=>{
    if(a.like!==undefined){if(!s.some(x=>x.text===a.like)){if(window.soft)return s;throw Error('nothing to like')};return s.map(x=>x.text===a.like?{...x,likes:x.likes+1}:x)}
    return [...s,{text:a.text,likes:0}]}})
  r.subscribe(()=>{const v=r.getSnapshot();states.push({texts:v.value.map(x=>x.text),likes:v.value.map(x=>x.likes),unsaved:v.unsaved,pending:v.pending,status:v.status,cursor:v.cursor,at:Date.now()})})
  return r.start()
}
window.ready=true`
let browser,site,port,routes={},sockets=new Set(),tamper=null,cuts=()=>{for(const s of sockets)s.terminate()}
before(async()=>{
  const files={'/':['text/html','<script type=module src=/page.js></script>'],'/page.js':['text/javascript',script],'/sdk.js':['text/javascript',readFileSync(new URL('./dist/index.js',import.meta.url))]}
  site=createServer((req,res)=>{const f=files[req.url];res.writeHead(f?200:404,{'content-type':f?.[0]??'text/plain'});res.end(f?.[1])})
  const peers=new WebSocketServer({noServer:true})
  site.on('upgrade',(req,socket,head)=>{
    const [,who]=req.url.split('/'),target=routes[who]?.()
    if(!target){socket.destroy();return}
    peers.handleUpgrade(req,socket,head,client=>{
      const up=new WebSocket(target.url,{ca:target.ca,perMessageDeflate:false,headers:{Authorization:'Bearer '+target.token}})
      sockets.add(client);client.on('close',()=>{sockets.delete(client);up.terminate()})
      for(const s of [client,up])s.on('error',()=>{})
      up.on('close',code=>client.close(code===1006?1011:code===1005?1000:code))
      up.on('message',(d,b)=>tamper?tamper(d,b,()=>client.send(d,{binary:b})):client.send(d,{binary:b}));client.on('message',(d,b)=>up.readyState===1&&up.send(d,{binary:b}))
    })
  })
  site.listen(0,'127.0.0.1');await once(site,'listening');port=site.address().port
  browser=await chromium.launch({executablePath:process.env.CHROMIUM??'/usr/bin/chromium',args:['--no-sandbox']})
})
after(async()=>{await browser?.close();cuts();site?.close();site?.closeAllConnections()})
async function person(t,who,room,early=true,context,sdk){
  context??=await browser.newContext();const page=await context.newPage();t.after(()=>page.close())
  if(sdk)await page.route('**/sdk.js',r=>r.fulfill({contentType:'text/javascript',body:readFileSync(sdk)}));await page.goto('http://127.0.0.1:'+port+'/');await page.waitForFunction(()=>window.ready)
  await page.evaluate(([p,r,e,k])=>window.open_(p,r,e,k),['/'+who,room,early,who])
  const p={page,context,send:a=>page.evaluate(a=>window.replica.send(a),typeof a==='string'?{text:a}:a),
    now:()=>page.evaluate(()=>window.states.at(-1)),all:()=>page.evaluate(()=>window.states),
    async until(ok,why){for(let i=0;i<1000;i++){const s=await p.now();if(s&&ok(s))return s;await sleep(10)}assert.fail(why+' '+JSON.stringify(await p.now()))}}
  await p.until(s=>s.status==='synced','sync');return p
}
async function direct(t){
  const actors={ann:credential('ann'),bob:credential('bob'),old:credential('old')}
  const f=await fixture(Object.values(actors),{early:true,packed:true});t.after(()=>f.close())
  for(const [who,a] of Object.entries(actors))routes[who]=()=>({url:f.url+'/v1/chat',ca:f.ca,token:a.token})
  const gate={hold:false,held:[],fail:()=>false}
  for(const name of ['append','appendRooms']){const call=f.store[name].bind(f.store);f.store[name]=async(...a)=>{if(gate.hold)await new Promise(r=>gate.held.push(r));if(gate.fail())throw Error('storage error');return call(...a)}}
  gate.go=()=>{gate.hold=false;for(const r of gate.held.splice(0))r()}
  return {...f,gate,entries:Object.fromEntries(Object.entries(actors).map(([k,a])=>[k,a.entry]))}
}
const once_=async p=>{for(const s of await p.all())assert.equal(new Set(s.texts).size,s.texts.length,'shown twice '+JSON.stringify(s))}
test('a reader sees an unsaved edit at once and a client without the option waits for the disk',async t=>{
  const {gate}=await direct(t),[ann,bob,old]=[await person(t,'ann','chat'),await person(t,'bob','chat'),await person(t,'old','chat',false)]
  gate.hold=true;await ann.send('hi')
  const s=await bob.until(s=>s.texts.includes('hi'),'preview');assert.equal(s.unsaved,1);assert.equal(s.cursor,'0')
  await sleep(200);assert.equal((await ann.now()).pending,1);assert.equal((await ann.now()).unsaved,0);assert.deepEqual((await old.now()).texts,[])
  gate.go()
  for(const p of [ann,bob,old])assert.deepEqual((await p.until(s=>s.cursor==='1'&&!s.pending&&!s.unsaved,'saved')).texts,['hi'])
  for(const p of [ann,bob,old]){await once_(p);assert.ok(!(await p.all()).some(s=>s.status==='error'))}
  const seen=(await bob.all()).map(s=>s.texts.length);assert.ok(seen.slice(seen.indexOf(1)).every(n=>n===1),'never flickers')
})
test('a failed save takes the edit off other screens, and the retry brings it back once',async t=>{
  const {gate}=await direct(t),ann=await person(t,'ann','chat'),bob=await person(t,'bob','chat')
  let fails=1;gate.hold=true;gate.fail=()=>fails-->0;await ann.send('x');await bob.until(s=>s.texts.length===1,'preview');gate.go()
  await bob.until(s=>s.texts.length===0&&s.unsaved===0,'withdrawn')
  await bob.until(s=>s.cursor==='1'&&s.texts.length===1,'retry');await ann.until(s=>!s.pending,'ack');await once_(bob);await once_(ann)
})
test('an answer to an edit that is later withdrawn does not stop anyone',async t=>{
  const {gate}=await direct(t),ann=await person(t,'ann','chat'),bob=await person(t,'bob','chat')
  gate.hold=true;let fails=1;gate.fail=()=>fails-->0
  await ann.send('x');await bob.until(s=>s.texts.length===1,'preview');await bob.page.evaluate(()=>window.replica.pause())
  await bob.send({text:'y'}).catch(()=>{});assert.deepEqual((await bob.now()).texts,['y'])
  await assert.rejects(bob.send({like:'x'}),/nothing to like/)
  await bob.page.evaluate(()=>window.replica.resume());gate.go()
  const [a,b]=[await ann.until(s=>s.cursor==='2'&&!s.pending,'ann'),await bob.until(s=>s.cursor==='2'&&!s.pending,'bob')]
  assert.deepEqual(a.texts,b.texts)
})
test('leaving, reloading and a second tab never keep or double an unsaved edit',async t=>{
  const {gate}=await direct(t),ann=await person(t,'ann','chat'),bob=await person(t,'bob','chat'),tab=await person(t,'bob','chat',true,bob.context)
  gate.hold=true;await ann.send('x');for(const p of [bob,tab])await p.until(s=>s.unsaved===1,'preview')
  cuts();await bob.until(s=>s.status!=='synced'&&!s.unsaved,'dropped');gate.go()
  for(const p of [ann,bob,tab])await p.until(s=>s.cursor==='1'&&!s.pending&&s.texts.length===1&&!s.unsaved,'back')
  for(let i=0;i<30;i++)await (i%3?bob:tab).send('n'+i)
  const last=[];for(const p of [ann,bob,tab]){last.push((await p.until(s=>s.cursor==='31'&&!s.pending&&!s.unsaved,'all')).texts);await once_(p)}
  assert.deepEqual(last[0],last[1]);assert.deepEqual(last[0],last[2])
})
test('random failures, drops and writers end in one history',async t=>{
  const {gate}=await direct(t),people=[await person(t,'ann','chat'),await person(t,'bob','chat'),await person(t,'old','chat',false)]
  gate.fail=()=>Math.random()<.2
  for(let i=0;i<60;i++){await people[i%3].send('m'+i);if(i%20===19)cuts();await sleep(Math.random()*60)}
  gate.fail=()=>false
  const last=[];for(const p of people){last.push((await p.until(s=>s.cursor==='60'&&!s.pending&&!s.unsaved,'end')).texts);await once_(p)}
  assert.deepEqual(last[0],last[1]);assert.deepEqual(last[0],last[2])
})
for(const soft of [false,true])test('an edit built on an unsaved one is never saved before it, reducer '+(soft?'ignoring':'throwing'),async t=>{
  const {gate}=await direct(t),ann=await person(t,'ann','chat'),bob=await person(t,'bob','chat'),old=await person(t,'old','chat',false)
  for(const p of [ann,bob,old])await p.page.evaluate(v=>{window.soft=v},soft)
  let fails=1;gate.hold=true;gate.fail=()=>fails-->0
  await ann.send('x');await bob.until(s=>s.unsaved===1,'preview');await bob.send({like:'x'});await bob.send('free')
  assert.deepEqual((await bob.now()).likes,[1,0]);await sleep(150);gate.go()
  for(const p of [ann,bob,old]){const s=await p.until(s=>s.cursor==='3'&&!s.pending&&!s.unsaved,'saved');assert.equal(s.likes[s.texts.indexOf('x')],1);assert.equal(s.status,'synced')}
})
test('an edit whose target never returns waits, blocks nothing and can be discarded',async t=>{
  const {gate}=await direct(t),ann=await person(t,'ann','chat'),bob=await person(t,'bob','chat')
  gate.hold=true;let fail=true;gate.fail=()=>fail;await ann.send('x');await bob.until(s=>s.unsaved===1,'preview');const id=await bob.send({like:'x'})
  await ann.page.evaluate(()=>window.replica.pause());gate.go();await bob.until(s=>!s.unsaved,'gone');fail=false
  await bob.send('y');await bob.until(s=>s.cursor==='1'&&s.pending===1&&s.status==='synced','others go on')
  const before=await bob.all();await sleep(700);assert.ok((await bob.all()).length-before.length<3,'does not spin')
  await bob.page.evaluate(id=>window.replica.discard(id),id);assert.equal((await bob.now()).pending,0)
  await assert.rejects(bob.page.evaluate(()=>window.replica.discard('nope')))
})
test('a stopped replica keeps no unsaved edit on screen',async t=>{
  const f=await direct(t),ann=await person(t,'ann','chat'),bob=await person(t,'bob','chat')
  f.gate.hold=true;await ann.send('x');await bob.until(s=>s.unsaved===1,'preview')
  f.app.reload([f.entries.ann]);await sleep(50);f.gate.go();await sleep(100)
  assert.deepEqual([(await bob.now()).texts,(await bob.now()).unsaved],[[],0])
})
test('the released SDK keeps working beside one that sees edits early',{skip:!process.env.OLD_SDK&&'set OLD_SDK'},async t=>{
  await direct(t);const ann=await person(t,'ann','chat'),old=await person(t,'old','chat',undefined,undefined,process.env.OLD_SDK),tab=await person(t,'ann','chat',true,ann.context,process.env.OLD_SDK)
  for(let i=0;i<20;i++)await [ann,old,tab][i%3].send('o'+i)
  const last=[];for(const p of [ann,old,tab]){last.push((await p.until(s=>s.cursor==='20'&&!s.pending,'all')).texts);await once_(p)}
  assert.deepEqual(last[0],last[1]);assert.deepEqual(last[0],last[2])
})
for(const early of [false,true])test('saved edits show on arrival without a pull, '+(early?'early':'saved first'),async t=>{
  const {app}=await direct(t),ann=await person(t,'ann','chat',early),bob=await person(t,'bob','chat',early);await sleep(300)
  const pulls=app.stats().pulled,sent=[]
  for(let i=0;i<30;i++){sent.push(Date.now());await ann.send('a'+i);await sleep(200)}
  for(const p of [ann,bob])assert.equal((await p.until(s=>s.cursor==='30'&&!s.pending&&!s.unsaved,'all')).texts.length,30)
  const states=await bob.all(),wait=sent.map((at,i)=>states.find(s=>s.texts.includes('a'+i)&&+s.cursor>i).at-at).sort((a,b)=>a-b)
  const used=app.stats().pulled-pulls;t.diagnostic(`saved copy on screen: median ${wait[15]} ms, p95 ${wait[28]} ms; pulls ${used}`)
  assert.ok(wait[15]<60,'waits '+wait[15]);assert.ok(used<=8,'pulls '+used)
})
for(const early of [false,true])test('lost, late and repeated notices leave one history, '+(early?'early':'saved first'),async t=>{
  await direct(t);const people=[await person(t,'ann','chat',early),await person(t,'bob','chat',early),await person(t,'old','chat',false)]
  people.push(await person(t,'bob','chat',early,people[1].context))
  tamper=(d,b,send)=>{
    if(!['event','saved','changed'].includes(JSON.parse(d).op))return send()
    const dice=Math.random()
    if(dice<.2)return
    if(dice<.5)return void setTimeout(send,Math.random()*200)
    send();if(dice<.7)send()
  }
  t.after(()=>{tamper=null})
  for(let i=0;i<120;i++){await people[i%4].send('m'+i);await sleep(Math.random()*30)}
  tamper=null
  const last=[];for(const p of people){last.push((await p.until(s=>s.cursor==='120'&&!s.pending&&!s.unsaved&&s.status==='synced','end')).texts);await once_(p);assert.ok(!(await p.all()).some(s=>['error','resync'].includes(s.status)))}
  for(const one of last)assert.deepEqual(one,last[0])
})
const lock=(p,ms)=>p.page.evaluate(ms=>new Promise((ok,no)=>{
  const open=indexedDB.open(window.store_)
  open.onerror=()=>no(open.error)
  open.onsuccess=()=>{const db=open.result,table=db.transaction('replicas','readwrite').objectStore('replicas'),end=performance.now()+ms;let first=true
    const spin=()=>{table.get('none').onsuccess=()=>{if(first){first=false;ok()}if(performance.now()<end)spin();else db.close()}};spin()}
}),ms)
const named=p=>p.page.evaluate(async()=>{window.store_=(await indexedDB.databases())[0].name})
for(const early of [false,true])test('an edit leaves while the browser is still saving it, '+(early?'early':'saved first'),async t=>{
  await direct(t);const ann=await person(t,'ann','chat',early),bob=await person(t,'bob','chat',early);await named(ann);await sleep(300)
  await lock(ann,600);await ann.page.evaluate(()=>{window.done=0;window.replica.send({text:'x'}).then(()=>{window.done=Date.now()})})
  const s=await bob.until(s=>s.texts.includes('x'),'seen');assert.equal(await ann.page.evaluate(()=>window.done),0,'still saving locally')
  assert.deepEqual((await ann.now()).texts,[]);const a=await ann.until(s=>s.cursor==='1'&&!s.pending,'saved');assert.deepEqual(a.texts,['x'])
  assert.ok(await ann.page.evaluate(()=>window.done)>=s.at);await once_(ann);await once_(bob)
  for(const text of ['a','b','c'])ann.send(text);assert.deepEqual((await bob.until(s=>s.cursor==='4','rest')).texts,['x','a','b','c'])
})
for(const early of [false,true])test('when the local write fails the answer of the server decides, '+(early?'early':'saved first'),async t=>{
  const {gate}=await direct(t),ann=await person(t,'ann','chat',early),bob=await person(t,'bob','chat',early);await sleep(300)
  const broken=()=>ann.page.evaluate(()=>{const put=IDBObjectStore.prototype.put;IDBObjectStore.prototype.put=function(){IDBObjectStore.prototype.put=put;throw new DOMException('full','QuotaExceededError')}})
  await broken();await ann.send('kept');for(const p of [ann,bob])assert.deepEqual((await p.until(s=>s.cursor==='1'&&!s.pending&&!s.unsaved,'kept')).texts,['kept'])
  await sleep(200);gate.hold=true;await broken();const lost=assert.rejects(ann.send('unknown'),/full|Quota/);await sleep(100);cuts();await lost;gate.go()
  for(const p of [ann,bob])assert.deepEqual((await p.until(s=>s.cursor==='2'&&!s.pending&&!s.unsaved&&s.status==='synced','both')).texts,['kept','unknown'])
  await once_(ann);await once_(bob)
})
for(const early of [false,true])test('a second tab that saves the edit first does not double it, '+(early?'early':'saved first'),async t=>{
  await direct(t);const ann=await person(t,'ann','chat',early),tab=await person(t,'ann','chat',early,ann.context);let raced=0
  for(let i=0;i<12;i++){
    await sleep(200);const row=ann.page.evaluate(i=>{const sent=window.replica.send({text:'x'+i});const end=performance.now()+150;while(performance.now()<end);return sent},i)
    await tab.until(s=>s.cursor===String(i+1),'tab');if(await Promise.race([row.then(()=>0),sleep(0).then(()=>1)]))raced++
    await row;for(const p of [ann,tab])assert.equal((await p.until(s=>s.cursor===String(i+1)&&!s.pending&&!s.unsaved,'one')).texts.length,i+1)
  }
  t.diagnostic('tab was first '+raced+' of 12');assert.ok(raced>0);await once_(ann);await once_(tab)
})
test('typing without a pause stays under the rate limit',async t=>{
  await direct(t);const ann=await person(t,'ann','chat'),bob=await person(t,'bob','chat')
  await ann.page.evaluate(async()=>{const end=Date.now()+12000;let i=0;while(Date.now()<end){window.replica.live({x:i});if(window.replica.getSnapshot().pending<100)await window.replica.send({text:'q'+i++});await new Promise(r=>setTimeout(r,20))}window.sent=i})
  const n=await ann.page.evaluate(()=>window.sent);t.diagnostic('edits '+n)
  assert.ok(!(await ann.all()).some(s=>s.status==='offline'),'never cut off')
  assert.equal((await bob.until(s=>s.cursor===String(n)&&!s.unsaved,'all')).texts.length,n)
})
test('through the relay: fast, and one history after the server is killed mid-save',{skip:!process.env.FANOUT&&'set FANOUT'},async t=>{
  const base=mkdtempSync((process.env.TMPDIR??'/tmp')+'/sdk-');let server,info
  const start=async()=>{
    server=spawn(process.execPath,[lab+'heavy-serve.mjs',process.env.FANOUT],{detached:true,stdio:['pipe','pipe','ignore'],env:{...process.env,CROWD:'1x3',BEHIND_PROXY:'1',STORE:base+'/store',EARLY:'1',TMPDIR:base}})
    info=JSON.parse((await once(createInterface({input:server.stdout}),'line'))[0])
  }
  t.after(()=>{try{process.kill(-server.pid,'SIGKILL')}catch{}rmSync(base,{recursive:true,force:true})})
  await start();for(let i=0;i<3;i++)routes['p'+i]=()=>info&&{url:`ws://127.0.0.1:${info.port}/live`,token:info.tokens.slice(i*43,i*43+43)}
  const people=[await person(t,'p0','r0'),await person(t,'p1','r0'),await person(t,'p2','r0',false)]
  const sent=[];for(let i=0;i<20;i++){sent.push(Date.now());await people[0].send('t'+i);await sleep(150)}
  for(const p of people)await p.until(s=>s.texts.length===20,'all')
  const wait=(list,i)=>list.find(s=>s.texts.includes('t'+i)).at-sent[i],mid=a=>a.sort((x,y)=>x-y)[a.length>>1]
  const a=await people[1].all(),b=await people[2].all();t.diagnostic(`median send to screen: early ${mid(sent.map((_,i)=>wait(a,i)))} ms, saved first ${mid(sent.map((_,i)=>wait(b,i)))} ms`)
  assert.equal(await people[1].page.evaluate(()=>window.replica.live({x:1})),false);assert.ok(!(await people[1].all()).some(s=>s.status==='offline'))
  for(let i=0;i<5;i++){
    await sleep(400);await people[0].send('w'+i);await people[1].until(s=>s.texts.includes('w'+i),'shown');const at=Date.now();await people[1].send({like:'w'+i})
    const s=await people[2].until(s=>s.likes[s.texts.indexOf('w'+i)]===1,'like');assert.ok(s.at-at<600,'an answer waits for the notice '+(s.at-at))
  }
  const flood=(async()=>{for(let i=0;i<60;i++){await people[0].send('t'+(20+i));await sleep(40)}})()
  for(let i=0;i<24;i++){const p=await person(t,'p1','r0',i%2===0);assert.ok(!(await p.all()).some(s=>s.status==='error'),'hello overtaken');await p.context.close()}
  await flood;let n=90;for(const p of people)await p.until(s=>s.cursor==='90'&&!s.pending,'flood')
  for(let kill=0;kill<5;kill++){
    for(let i=0;i<9;i++)people[i%3].send('k'+n++);await sleep(10+Math.random()*60)
    info=null;process.kill(-server.pid,'SIGKILL');await once(server,'exit');await start()
    const last=[];for(const p of people){last.push((await p.until(s=>s.cursor===String(n)&&!s.pending&&!s.unsaved,'after kill')).texts);await once_(p)}
    assert.deepEqual(last[0],last[1]);assert.deepEqual(last[0],last[2])
  }
})
test('broken edits and cursors from a member stop nobody, now or later',async t=>{
  const f=await direct(t),ann=await person(t,'ann','chat'),bob=await person(t,'bob','chat',false)
  const ws=new WebSocket(f.url+'/v1/chat',{ca:f.ca,headers:{Authorization:'Bearer '+routes.old().token}}),replies=[]
  ws.on('message',d=>replies.push(JSON.parse(d)));while(!replies.length)await sleep(5)
  const {room,g}=replies[0],say=m=>ws.send(JSON.stringify({v:1,room,g,...m}))
  for(const [i,bytes] of [Buffer.from('}{ not json'),Buffer.from([255,254]),Buffer.from('null'),Buffer.from('{"id":"a b","action":{}}'),Buffer.from('{"id":"ok","action":null}'),Buffer.from('{"id":"ok2","action":{"like":"nothing"}}')].entries()){
    say({op:'live',data:bytes.toString('base64')});say({op:'push',id:'bad'+i,data:bytes.toString('base64')})
    while(!replies.some(m=>m.op==='ack'&&m.id==='bad'+i))await sleep(5)
    await ann.send('n'+i)
  }
  const late=await person(t,'old','chat')
  const all=[];for(const p of [ann,bob,late])all.push(await p.until(s=>s.cursor==='12'&&!s.pending&&s.status==='synced','all'))
  for(const s of all)assert.deepEqual(s.texts,['n0','n1','n2','n3','n4','n5'])
  await bob.page.reload();ws.terminate()
})
