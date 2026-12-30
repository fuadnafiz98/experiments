import {test as plain,after,afterEach} from 'node:test'
import assert from 'node:assert/strict'
import tls from 'node:tls'
import net from 'node:net'
import {spawn,execFileSync} from 'node:child_process'
import {createInterface} from 'node:readline'
import {createHash,randomBytes} from 'node:crypto'
import {mkdtempSync,readFileSync,rmSync} from 'node:fs'
import {tmpdir} from 'node:os'
import {join} from 'node:path'
import {once} from 'node:events'
import {setTimeout as sleep} from 'node:timers/promises'
import {Worker} from 'node:worker_threads'
import {deflateRawSync,constants} from 'node:zlib'
import {WebSocket} from 'ws'
const dir=mkdtempSync(join(tmpdir(),'fanout-test-'))
execFileSync('openssl',['req','-x509','-newkey','ec','-pkeyopt','ec_paramgen_curve:prime256v1','-nodes','-days','1','-subj','/CN=localhost',
  '-addext','subjectAltName=IP:127.0.0.1','-keyout',dir+'/key','-out',dir+'/cert'],{stdio:'ignore'})
const ca=readFileSync(dir+'/cert')
after(()=>rmSync(dir,{recursive:true}))
const children=new Set()
afterEach(()=>{for(const p of children)p.kill('SIGKILL');children.clear()})
const test=(name,f,timeout=15000)=>plain(name,{timeout},f)
const closed=s=>new Promise(r=>s.on('close',r))
const hash=t=>createHash('sha256').update(t).digest()
async function edge(settings={},address='127.0.0.1',files){
  const p=spawn(...files?['sh',['-c','ulimit -n '+files+' && exec "$0" "$@"',process.env.FANOUT,dir+'/cert',dir+'/key','0',address]]:[process.env.FANOUT,[dir+'/cert',dir+'/key','0',address]],{stdio:['pipe','pipe','inherit','pipe'],env:{...process.env,STATS:'100',TUNNEL_FD:'3',...settings}})
  const up=[];let held=Buffer.alloc(0)
  p.stdio[3].on('data',d=>{held=Buffer.concat([held,d]);while(held.length>=4&&held.length>=4+held.readUInt32LE()){const n=held.readUInt32LE(),b=held.subarray(4,4+n);up.push({type:String.fromCharCode(b[0]),id:Buffer.from(b.subarray(1,9)),body:Buffer.from(b.subarray(9))});held=held.subarray(4+n)}})
  children.add(p)
  const lines=createInterface({input:p.stdout});let last={}
  const {port}=JSON.parse((await once(lines,'line'))[0])
  lines.on('line',l=>last=JSON.parse(l))
  const put=(type,...parts)=>{const b=Buffer.concat(parts),h=Buffer.alloc(5);h.writeUInt32LE(b.length+1);h[4]=type.charCodeAt();p.stdin.write(Buffer.concat([h,b]))}
  const u32=n=>{const b=Buffer.alloc(4);b.writeUInt32LE(n);return b}
  const e={port,p,up,put,answer(id,text){put('A',id,Buffer.from(text))},cut(id){put('K',id)},stats:()=>last,
    ticket:()=>randomBytes(32).toString('base64url'),
    grant(room,write=false,t=e.ticket()){put('G',u32(room),Buffer.of(Number(write)),hash(t));return t},
    revoke(t){put('X',hash(t))},
    event(room,data,op=1){put('E',u32(room),Buffer.of(op),Buffer.from(data))},
    async join(token,query,deflate=false,after){
      const ws=new WebSocket(`${settings.BEHIND_PROXY?'ws':'wss'}://127.0.0.1:${port}/live`+(query?'?t='+token:'')+(after===undefined?'':(query?'&':'?')+'after='+after),{ca,perMessageDeflate:deflate,headers:query?{}:{Authorization:'Bearer '+token}})
      ws.got=[];ws.on('message',(d,binary)=>ws.got.push(binary?d:d.toString()));ws.on('error',()=>{})
      ws.gone=closed(ws);await once(ws,'open');return ws
    },
    async until(f,why){for(let i=0;i<600;i++){if(f())return;await sleep(10)}assert.fail(why+' '+JSON.stringify(last))},
    async close(){const x=once(p,'exit');p.stdin.end();assert.equal((await x)[0],0)}}
  return e
}
const body=n=>{const b=randomBytes(n);if(n>7)b[7]&=63;return b}
const range=n=>Array.from({length:n},(_,i)=>String(i))
test('rooms are isolated, ordered and complete',async()=>{
  const e=await edge(),peers=[]
  for(let i=0;i<60;i++)peers.push(await e.join(e.grant(i%6),i%2))
  for(let k=0;k<200;k++)for(let r=0;r<6;r++)e.event(r,r+':'+k)
  await e.until(()=>peers.every(p=>p.got.length>=200),'delivery')
  await sleep(50)
  peers.forEach((p,i)=>assert.deepEqual(p.got,range(200).map(k=>i%6+':'+k)))
  await e.until(()=>e.stats().deliveries===12000,'count');await e.close()
})
test('unknown, revoked and malformed tokens are refused',async()=>{
  const e=await edge()
  await assert.rejects(e.join('nope'));await assert.rejects(e.join(''))
  const t=e.grant(1),a=await e.join(t),b=await e.join(e.grant(1))
  e.revoke(t);await a.gone
  await assert.rejects(e.join(t))
  e.event(1,'after');await e.until(()=>b.got.length===1,'survivor');assert.deepEqual(a.got,[]);await e.close()
})
test('a client may arrive just before its ticket',async()=>{
  for(const settings of [{},{BEHIND_PROXY:'1'}]){
    const e=await edge(settings),early=Array.from({length:40},()=>e.ticket()),joins=early.map(t=>e.join(t))
    const gone=[e.join(e.ticket()),e.join(e.ticket())].map(j=>assert.rejects(j))
    await sleep(150);early.forEach((t,i)=>e.grant(i%3,false,t))
    const peers=await Promise.all(joins);for(let r=0;r<3;r++)e.event(r,'room'+r)
    await e.until(()=>peers.every(p=>p.got.length===1),'delivery');peers.forEach((p,i)=>assert.equal(p.got[0],'room'+i%3))
    await Promise.all(gone);await e.close()
  }
})
test('a ticket revoked while its client is joining lets nobody in',async()=>{
  const e=await edge()
  for(const pause of [0,2,5,10,20,40]){
    const tickets=Array.from({length:40},(_,i)=>e.grant(i%3)),joins=tickets.map(t=>e.join(t,false,false,0).catch(()=>null))
    await sleep(pause);tickets.forEach(e.revoke)
    for(const p of await Promise.all(joins))if(p)await p.gone
  }
  await e.until(()=>e.stats().open===0,'empty');await e.close()
})
test('a reader without write access cannot publish; a writer can',async()=>{
  const e=await edge(),w=await e.join(e.grant(2,true)),r=await e.join(e.grant(2)),other=await e.join(e.grant(3))
  w.send('hello');await e.until(()=>r.got.length===1&&w.got.length===1,'live')
  assert.equal(r.got[0],'hello');w.send(Buffer.from([0,255,1]));await e.until(()=>r.got.length===2,'binary')
  assert.deepEqual(r.got[1],Buffer.from([0,255,1]));r.send('x');await r.gone;assert.deepEqual(other.got,[]);await e.close()
})
test('ephemeral publishing is rate limited',async()=>{
  const e=await edge(),w=await e.join(e.grant(2,true))
  for(let i=0;i<500;i++)w.send('c'+i)
  await e.until(()=>e.stats().live+e.stats().dropped===500,'drain');assert.ok(e.stats().live<120&&e.stats().dropped>380);await e.close()
})
test('ping, close and oversized or unmasked frames',async()=>{
  const e=await edge(),a=await e.join(e.grant(1,true))
  a.ping('hi');assert.equal(String((await once(a,'pong'))[0]),'hi');a.close();await a.gone
  const b=await e.join(e.grant(1,true));b.send(Buffer.alloc(3000));await b.gone
  const c=await e.join(e.grant(1,true));c._socket.write(Buffer.from([0x81,1,65]));await c.gone;await e.close()
})
test('one stalled reader per room neither delays peers nor grows memory',async()=>{
  const e=await edge(),fast=[],stalled=[]
  for(let r=0;r<4;r++){
    for(let i=0;i<5;i++)fast.push(await e.join(e.grant(r)))
    const s=await e.join(e.grant(r));s._socket.pause();stalled.push(s)
  }
  await sleep(150);const before=e.stats().rssKiB,body='z'.repeat(5000),late=[]
  for(let k=0;k<900;k++){
    const t=performance.now();for(let r=0;r<4;r++)e.event(r,k+body)
    if(k%10===9){await e.until(()=>fast.every(p=>p.got.length===k+1),'fast peers');late.push(performance.now()-t)}
  }
  await e.until(()=>e.stats().slow===4,'eviction')
  assert.ok(Math.max(...late)<1500,late.join());fast.forEach(p=>p.got.forEach((m,k)=>assert.equal(parseInt(m),k)))
  if(!process.env.SANITIZED)assert.ok(e.stats().rssKiB-before<12000,'grew '+(e.stats().rssKiB-before))
  assert.equal(e.stats().open,20);stalled.forEach(s=>s.terminate());await e.close()
})
test('a short pause resumes with nothing lost, merging the backlog',async()=>{
  const e=await edge(),a=await e.join(e.grant(9)),body='y'.repeat(900)
  a._socket.pause()
  let k=0;for(;k<4000&&!e.halt;k++){e.event(9,k+body);if(k%50===49){await sleep(15);if(e.stats().deliveries<k-60)break}}
  k++;a._socket.resume();await e.until(()=>a.got.length>=k||a.readyState>1,'resume')
  a.got.forEach((m,i)=>assert.equal(parseInt(m),i));assert.equal(a.got.length,k);assert.equal(e.stats().slow,0)
  await e.until(()=>e.stats().records<e.stats().deliveries,'merged');await e.close()
})
test('garbage before and after the handshake only affects its sender',async()=>{
  const e=await edge(),good=await e.join(e.grant(1))
  const {connect}=await import('node:net')
  for(const junk of ['GET / HTTP/1.1\r\n\r\n',randomBytes(600)]){const s=connect(e.port,'127.0.0.1');s.on('error',()=>{});s.write(junk);await closed(s)}
  for(const junk of ['POST / HTTP/1.1\r\n\r\n','A'.repeat(5000),randomBytes(3000)]){
    const s=tls.connect({port:e.port,host:'127.0.0.1',ca});s.on('error',()=>{});await once(s,'secureConnect');s.write(junk);s.resume();if(junk.length<100)s.end();await closed(s)
  }
  e.event(1,'fine');await e.until(()=>good.got.length===1,'survives');await e.close()
},40000)
test('churn while broadcasting keeps every stream contiguous',async()=>{
  const e=await edge();let on=true,k=0
  const feed=(async()=>{while(on){for(let r=0;r<3;r++)e.event(r,String(k));k++;await sleep(1)}})()
  await Promise.all(range(12).map(async(_,i)=>{for(let n=0;n<12;n++){
    const ws=await e.join(e.grant(i%3));await sleep(Math.random()*40);ws.terminate();await ws.gone
    ws.got.forEach((m,j)=>assert.equal(+m,+ws.got[0]+j))
  }}))
  on=false;await feed;await e.until(()=>e.stats().open===0,'closed');await e.close()
})
test('live messages gather briefly while committed events go at once and keep order',async()=>{
  const e=await edge(),w=[],peers=[]
  for(let i=0;i<8;i++)w.push(await e.join(e.grant(4,true)))
  for(let i=0;i<8;i++)peers.push(await e.join(e.grant(4)))
  await sleep(150);const before=e.stats()
  for(let k=0;k<20;k++){w.forEach((s,i)=>s.send(i+':'+k));await sleep(10)}
  await e.until(()=>peers.every(p=>p.got.length===160),'live')
  peers.forEach(p=>assert.deepEqual(p.got,peers[0].got))
  await sleep(150);const sent=e.stats().records-before.records
  assert.ok(sent<1000,'2560 deliveries took '+sent+' sends')
  w[0].send('live');await sleep(5);const t=performance.now();e.event(4,'saved')
  await e.until(()=>peers.every(p=>p.got.at(-1)==='saved'),'saved');assert.ok(performance.now()-t<30)
  peers.forEach(p=>assert.equal(p.got.at(-2),'live'));await e.close()
})
test('behind a proxy it speaks plain WebSocket with the same checks',async()=>{
  const e=await edge({BEHIND_PROXY:'1'}),w=await e.join(e.grant(1,true)),r=await e.join(e.grant(1)),other=await e.join(e.grant(2))
  await assert.rejects(e.join('nope'))
  for(let i=0;i<300;i++)e.event(1,String(i))
  await e.until(()=>r.got.length===300&&w.got.length===300,'delivery');assert.deepEqual(r.got,range(300))
  w.send('live');await e.until(()=>r.got.length===301,'live');assert.equal(r.got[300],'live')
  r.send('x');await r.gone;assert.deepEqual(other.got,[]);await e.close()
})
test('unencrypted mode refuses any address outside loopback',async()=>{
  const start=(settings,address)=>{
    const p=spawn(process.env.FANOUT,[dir+'/cert',dir+'/key','0',address],{stdio:['pipe','pipe','pipe'],env:{...process.env,...settings}})
    children.add(p);let error='';p.stderr.on('data',d=>error+=d)
    return Promise.race([once(p.stdout,'data').then(()=>'started'),once(p,'close').then(([code])=>code+' '+error)])
  }
  assert.match(await start({BEHIND_PROXY:'1'},'0.0.0.0'),/^1 unencrypted mode is limited to loopback/)
  assert.equal(await start({},'0.0.0.0'),'started')
})
test('events of every size arrive whole, in order and beside small ones',async()=>{
  const e=await edge(),peers=[];for(let i=0;i<12;i++)peers.push(await e.join(e.grant(i%2)))
  const sizes=[1,125,126,5999,6001,15990,15999,16000,16001,31999,32001,65535,65536,100000,131000],sent=[]
  for(const n of sizes){const b=body(n);sent.push(b);e.event(0,b,2);const t=body(9);sent.push(t);e.event(0,t,2);e.event(1,'s')}
  await e.until(()=>peers.every((p,i)=>p.got.length===(i%2?sizes.length:sent.length)),'delivery')
  peers.forEach((p,i)=>{if(i%2===0)p.got.forEach((b,k)=>assert.ok(b.equals(sent[k]),'event '+k))})
  await e.close()
})
test('a paused reader resumes in the middle of a large event',async()=>{
  const e=await edge(),slow=await e.join(e.grant(1)),fast=await e.join(e.grant(1)),sent=[]
  slow._socket.pause()
  for(let i=0;i<14;i++){const b=body(100000);sent.push(b);e.event(1,b,2)}
  await e.until(()=>fast.got.length===14,'fast');slow._socket.resume()
  await e.until(()=>slow.got.length===14,'slow');slow.got.forEach((b,k)=>assert.ok(b.equals(sent[k])));await e.close()
})
test('one connection carries requests, answers, live messages and events',async()=>{
  const e=await edge(),token=e.grant(7,3),a=await e.join(token),b=await e.join(e.grant(7,3))
  await e.until(()=>e.up.length===2,'opening')
  const [open]=e.up;assert.equal(open.type,'O');assert.equal(open.body.readUInt32LE(),7);assert.deepEqual(open.body.subarray(4),hash(token))
  a.send('request');const large='q'.repeat(89000);a.send(large)
  await e.until(()=>e.up.length===4,'requests')
  assert.deepEqual(e.up.slice(2).map(m=>[m.type,m.body.toString()]),[['T','request'],['T',large]]);assert.deepEqual(e.up[2].id,open.id)
  a.send('par',{fin:false});a.ping('p');a.send('ti',{fin:false});a.send('al')
  await e.until(()=>e.up.length===5,'fragments');assert.equal(e.up[4].body.toString(),'partial')
  const body=randomBytes(90000);body[7]=0
  e.event(7,body,2);e.answer(open.id,'answer');e.answer(open.id,'z'.repeat(100000));e.event(7,'after',2)
  await e.until(()=>a.got.length===4&&b.got.length===2,'answers')
  assert.deepEqual(a.got.filter(m=>typeof m==='string').map(m=>m.length),[6,100000]);assert.deepEqual(a.got.filter(m=>typeof m!=='string').map(m=>m.length),[90000,5])
  b.send(Buffer.from('move'));await e.until(()=>a.got.length===5,'live')
  assert.deepEqual(a.got[4],Buffer.concat([Buffer.alloc(8),Buffer.from('move')]))
  a.terminate();await e.until(()=>e.up.some(m=>m.type==='Q'&&m.id.equals(open.id)),'closing')
  e.answer(open.id,'nobody');e.cut(e.up[1].id);await b.gone;await e.close()
})
test('a tunnel refuses oversized and misused frames, and readers have none',async()=>{
  const e=await edge()
  const attempt=async(access,f)=>{const ws=await e.join(e.grant(3,access));f(ws);await ws.gone}
  await attempt(3,ws=>ws.send('x'.repeat(90001)))
  await attempt(3,ws=>{ws.send('x'.repeat(60000),{fin:false});ws.send('x'.repeat(60000))})
  await attempt(3,ws=>ws.send(randomBytes(2049)))
  await attempt(2,ws=>ws.send(randomBytes(20)))
  await attempt(0,ws=>ws.send('request'))
  assert.equal(e.up.filter(m=>m.type==='T').length,0);await e.close()
})
const text=n=>Array.from({length:n},(_,i)=>'line '+i%97+' of a shared document\n').join('').slice(0,n)
test('compressed and plain readers of a room get the same events',async()=>{
  const e=await edge(),peers=[];for(let i=0;i<9;i++)peers.push(await e.join(e.grant(1),false,i%3>0))
  assert.equal(peers[0].extensions,'');assert.match(peers[1].extensions,/permessage-deflate/)
  const sent=[]
  for(const n of [1,511,512,513,6000,16000,65536,130000]){sent.push(Buffer.from(text(n)));if(n>7)sent.at(-1)[7]&=63;sent.push(body(n))}
  for(const b of sent)e.event(1,b,2)
  await e.until(()=>peers.every(p=>p.got.length===sent.length),'delivery')
  for(const p of peers)p.got.forEach((b,k)=>assert.ok(b.equals(sent[k]),'event '+k))
  await e.until(()=>e.stats().packed===6,'packed once each');await e.close()
})
test('a room without plain readers still serves one who joins later',async()=>{
  const e=await edge(),a=await e.join(e.grant(1),false,true),body=text(50000)
  e.event(1,body);await e.until(()=>a.got.length===1,'first')
  const b=await e.join(e.grant(1));e.event(1,body)
  await e.until(()=>a.got.length===2&&b.got.length===1,'second');assert.equal(b.got[0],body);assert.equal(a.got[1],body)
  a.terminate();await a.gone;e.event(1,body);await e.until(()=>b.got.length===2,'third')
  const c=await e.join(e.grant(1),false,true);e.event(1,body)
  await e.until(()=>c.got.length===1&&b.got.length===3,'fourth')
  await e.until(()=>e.stats().bytes>150000&&e.stats().bytes<200000,'bytes');await e.close()
})
test('compression can be turned off',async()=>{
  const e=await edge({DEFLATE_LEVEL:'0'}),a=await e.join(e.grant(1),false,true)
  assert.equal(a.extensions,'');e.event(1,text(5000));await e.until(()=>a.got.length===1,'plain');await e.until(()=>e.stats().events===1,'report');assert.equal(e.stats().packed,0);await e.close()
})
test('compressed requests and live messages are read, also in fragments',async()=>{
  const e=await edge(),a=await e.join(e.grant(1,3),false,{threshold:0}),w=await e.join(e.grant(2,1),false,{threshold:0})
  const long=text(89000)
  a.send('request');a.send(long);a.send('');a.send(text(3000),{fin:false});a.ping();a.send('end',{fin:true})
  await e.until(()=>e.up.filter(m=>m.type==='T').length===4,'requests')
  assert.deepEqual(e.up.filter(m=>m.type==='T').map(m=>m.body.toString()),['request',long,'',text(3000)+'end'])
  a.send(Buffer.from('move'));w.send('hi');await e.until(()=>a.got.length===1&&w.got.length===1,'live')
  assert.deepEqual(a.got[0],Buffer.concat([Buffer.alloc(8),Buffer.from('move')]));assert.equal(w.got[0],'hi');await e.close()
})
async function raw(e,token,offer){
  const s=tls.connect({port:e.port,host:'127.0.0.1',ca});s.on('error',()=>{});s.gone=closed(s);await once(s,'secureConnect')
  s.write('GET /live HTTP/1.1\r\nHost: x\r\nSec-WebSocket-Key: dGhlIHNhbXBsZSBub25jZQ==\r\nAuthorization: Bearer '+token+(offer?'\r\nSec-WebSocket-Extensions: '+offer:'')+'\r\n\r\n')
  s.head=(await once(s,'data'))[0].toString('latin1');s.resume();return s
}
function masked(first,body){
  const head=body.length<126?Buffer.of(first,128|body.length):Buffer.of(first,254,body.length>>8,body.length&255)
  return Buffer.concat([head,Buffer.alloc(4),body])
}
const squeezed=b=>deflateRawSync(b,{finishFlush:constants.Z_SYNC_FLUSH}).subarray(0,-4)
test('only offers the relay can honour are accepted',async()=>{
  const e=await edge()
  for(const [offer,ok] of [['permessage-deflate',true],['permessage-deflate; client_max_window_bits',true],['x-other, permessage-deflate;server_no_context_takeover',true],
    ['permessage-deflate; server_max_window_bits=10',false],['permessage-deflate; server_max_window_bits=10, permessage-deflate',true],['permessage-deflate; server_max_window_bits=15',true],
    ['permessage-deflate; strange',false],['permessage-deflate; client_max_window_bits; client_max_window_bits',false],['permessage-deflated',false],[';;,,;',false],['',false]]){
    const s=await raw(e,e.grant(1),offer);assert.match(s.head,/^HTTP\/1.1 101 /);assert.equal(s.head.includes('permessage-deflate'),ok,offer);s.destroy()
  }
  await e.close()
})
test('hostile compressed frames only close their own connection',async()=>{
  const e=await edge(),safe=await e.join(e.grant(1),false,true),offer='permessage-deflate'
  const bomb=squeezed(Buffer.alloc(20_000_000)),fits=squeezed(Buffer.alloc(90000,97))
  const refused=async(bytes,access=3,o=offer)=>{const s=await raw(e,e.grant(1,access),o);s.write(bytes);await s.gone}
  await refused(masked(0xc1,bomb))
  await refused(masked(0xc1,squeezed(Buffer.alloc(90001,97))))
  await refused(masked(0xc2,squeezed(Buffer.alloc(2049))))
  await refused(masked(0xc2,squeezed(Buffer.alloc(2049))),1)
  await refused(masked(0xc1,randomBytes(400)))
  await refused(masked(0xc1,squeezed(Buffer.from(text(5000))).subarray(0,40)))
  await refused(masked(0xc1,squeezed(Buffer.from('x'))),3,'')
  await refused(masked(0xc9,Buffer.alloc(0)))
  await refused(masked(0xe1,squeezed(Buffer.from('x'))))
  await refused(Buffer.concat([masked(0x41,squeezed(Buffer.from('x'))),masked(0xc0,Buffer.alloc(1))]))
  assert.equal(e.up.filter(m=>m.type==='T').length,0)
  const s=await raw(e,e.grant(1,3),offer);s.write(masked(0xc1,fits))
  s.write(masked(0xc1,Buffer.concat([deflateRawSync(Buffer.from('final')),Buffer.alloc(1)])))
  await e.until(()=>e.up.filter(m=>m.type==='T').length===2,'valid')
  assert.deepEqual(e.up.filter(m=>m.type==='T').map(m=>m.body.length),[90000,5])
  e.event(1,text(9000));await e.until(()=>safe.got.length===1,'survivor');s.destroy();await e.close()
})
const seq=(n,text)=>{const b=Buffer.alloc(8);b.writeBigUInt64LE(BigInt(n));return Buffer.concat([b,Buffer.from(text)])}
const read=b=>Number(b.readBigUInt64LE())+':'+b.subarray(8)
test('a returning client gets exactly what it missed, then live edits',async()=>{
  const e=await edge()
  for(const deflate of [false,true]){
    const room=deflate?1:2,big='word '.repeat(9000),stay=await e.join(e.grant(room),false,deflate),t=e.grant(room,3)
    for(let k=1;k<=40;k++)e.event(room,seq(k,k%10?'k'+k:big+k),2)
    await e.until(()=>stay.got.length===40,'history')
    const back=await e.join(t,deflate,deflate,17);e.event(room,seq(41,'new'),2)
    await e.until(()=>back.got.length===25,'replay')
    assert.deepEqual(JSON.parse(back.got[0]),{v:1,op:'resumed',head:'40'})
    assert.deepEqual(back.got.slice(1).map(read),stay.got.slice(17).map(read).concat(stay.got.length>40?[]:['41:new']))
  }
  await e.close()
})
test('edits are kept while nobody is in the room',async()=>{
  const e=await edge(),first=await e.join(e.grant(1));e.event(1,seq(1,'a'),2);await e.until(()=>first.got.length===1,'first')
  first.close();await first.gone;await e.until(()=>e.stats().open===0,'empty')
  for(let k=2;k<=5;k++)e.event(1,seq(k,'b'.repeat(900)+k),2)
  await e.until(()=>e.stats().events===5,'events')
  const back=await e.join(e.grant(1),false,true,1);await e.until(()=>back.got.length===5,'replay')
  assert.deepEqual(back.got.slice(1).map(b=>Number(b.readBigUInt64LE())),[2,3,4,5])
  const level=await e.join(e.grant(1),false,false,5);await e.until(()=>level.got.length===1,'level')
  assert.equal(JSON.parse(level.got[0]).op,'resumed');await sleep(50);assert.equal(level.got.length,1)
  const plain=await e.join(e.grant(1),false,false,2);await e.until(()=>plain.got.length===1,'packed only');assert.equal(JSON.parse(plain.got[0]).op,'missed')
  await e.close()
})
test('a client gone too long is told to ask for the edits',async()=>{
  const e=await edge({PAST_MIB:'1',DEFLATE_LEVEL:'0'}),stay=await e.join(e.grant(1))
  for(let k=1;k<=60;k++){e.event(1,seq(k,'x'.repeat(60000)),2);await e.until(()=>stay.got.length===k,'delivery')}
  const kept=Number(process.env.LANES??1)>1?1:10
  for(const [after,op] of [[3,'missed'],[60-kept,'resumed'],[61,'missed'],[0,'missed']]){
    const back=await e.join(e.grant(1),false,false,after);await e.until(()=>back.got.length>0,'answer')
    assert.equal(JSON.parse(back.got[0]).op,op,String(after))
  }
  const other=await e.join(e.grant(9),false,false,4);await e.until(()=>other.got.length===1,'unknown room');assert.equal(JSON.parse(other.got[0]).op,'missed')
  e.event(1,seq(70,'gap'),2);await e.until(()=>stay.got.length===61,'gap')
  const past=await e.join(e.grant(1),false,false,60);await e.until(()=>past.got.length===1,'past gap');assert.equal(JSON.parse(past.got[0]).op,'missed')
  const off=await edge({PAST_MIB:'0'}),one=await off.join(off.grant(1),false,false,0);off.event(1,seq(1,'a'),2)
  await off.until(()=>one.got.length===2,'off');assert.equal(JSON.parse(one.got[0]).op,'missed')
  await off.close();await e.close()
})
const word=n=>{const b=Buffer.alloc(8);b.writeBigUInt64LE(BigInt(n));return b},place=n=>{const b=Buffer.alloc(4);b.writeUInt32LE(n);return b}
const kinds=p=>p.got.filter(m=>typeof m!=='string').map(m=>Number(m.readBigUInt64LE()>>62n))
const early=e=>({
  show:(tag,text)=>e.event(1,Buffer.concat([word(2n<<62n|tag),Buffer.from(text)]),2),withdraw:tag=>e.event(1,word(3n<<62n|tag),2),
  save:(tag,n,text,type='S')=>e.put(type,place(1),word(tag),word(n),Buffer.from(text)),
  async aware(deflate=false,after){
    const seen=e.up.length,p=await e.join(e.grant(1,3),false,deflate,after);await e.until(()=>e.up.length>seen,'opening')
    e.put('W',e.up[seen].id);await sleep(20);return p
  }})
test('an edit shown early is confirmed by name, and others get it whole once saved',async()=>{
  const e=await edge(),{show,save,withdraw,aware}=early(e),long='word '.repeat(3000)
  for(const deflate of [false,true]){
    const base=deflate?3n:0n,a=await aware(deflate),old=await e.join(e.grant(1),false,!deflate)
    show(5n,'a');show(6n,long);show(7n,'c');await e.until(()=>a.got.length===3,'shown')
    assert.deepEqual(a.got.map(m=>[m.readBigUInt64LE()>>62n,String(m.subarray(8))]),[[2n,'a'],[2n,long],[2n,'c']]);assert.equal(old.got.length,0)
    save(5n,base+1n,'a');save(6n,base+2n,long);withdraw(7n);await e.until(()=>a.got.length===6&&old.got.length===2,'confirmed')
    assert.deepEqual(a.got.slice(3,5),[1n,2n].map((n,i)=>Buffer.concat([word(1n<<62n|base+n),word(5n+BigInt(i))])));assert.deepEqual(a.got[5],word(3n<<62n|7n))
    save(8n,base+3n,'d');await e.until(()=>old.got.length===3,'whole');assert.deepEqual(old.got.map(read),[base+1n+':a',base+2n+':'+long,base+3n+':d'])
    const back=await e.join(e.grant(1),false,deflate,Number(base));await e.until(()=>back.got.length>=4,'replay')
    assert.equal(JSON.parse(back.got[0]).head,String(base+3n));assert.deepEqual(back.got.slice(1,4).map(read),old.got.map(read))
    for(const p of [a,old,back]){p.terminate();await p.gone}
    await e.until(()=>e.stats().open===0,'left')
  }
  await e.close()
})
test('a repeated save heals readers without entering the replay log, and doubt empties it',async()=>{
  const e=await edge(),{save,aware}=early(e),a=await aware(),old=await e.join(e.grant(1))
  save(1n,1n,'a');save(2n,2n,'b');save(1n,1n,'a','R');await e.until(()=>a.got.length===3&&old.got.length===3,'frames')
  assert.deepEqual(kinds(a),[1,1,1]);assert.deepEqual(old.got.map(read),['1:a','2:b','1:a'])
  const back=await e.join(e.grant(1),false,false,1);await e.until(()=>back.got.length===2,'replay');assert.equal(read(back.got[1]),'2:b')
  e.put('U',place(1),Buffer.from('look'));await e.until(()=>a.got.at(-1)==='look'&&old.got.at(-1)==='look','hint')
  const late=await e.join(e.grant(1),false,false,2);await e.until(()=>late.got.length===1,'answer');assert.equal(JSON.parse(late.got[0]).op,'missed')
  save(4n,4n,'d');const level=await e.join(e.grant(1),false,false,4);await e.until(()=>level.got.length===1,'level');assert.equal(JSON.parse(level.got[0]).op,'resumed')
  await e.close()
})
test('a saved notice waits for the next frame of its room, but not for long',async()=>{
  const e=await edge({CONFIRM_MS:'500'}),{show,save,withdraw,aware}=early(e),a=await aware(),other=await e.join(e.grant(2))
  show(1n,'a');await e.until(()=>a.got.length===1,'shown');save(1n,1n,'a');await sleep(150);assert.deepEqual(kinds(a),[2])
  show(2n,'b');await e.until(()=>a.got.length===3,'carried');assert.deepEqual(kinds(a),[2,1,2])
  let at=Date.now();save(2n,2n,'b');await e.until(()=>a.got.length===4,'alone');assert.ok(Date.now()-at>350&&Date.now()-at<900,'after the wait')
  show(3n,'c');show(4n,'d');save(3n,3n,'c');at=Date.now();withdraw(4n);await e.until(()=>a.got.length===8,'withdrawn');assert.ok(Date.now()-at<300);assert.deepEqual(kinds(a).slice(4),[2,2,1,3])
  for(let k=10n;k<410n;k++)save(k,k,'x');await e.until(()=>a.got.length===408,'a long log goes at once')
  save(500n,410n,'y');a.terminate();await a.gone;await sleep(700);e.event(2,'z');await e.until(()=>other.got.length===1,'alive');await e.close()
})
test('saved notices can go at once',async()=>{
  const e=await edge({CONFIRM_MS:'0'}),{show,save,aware}=early(e),a=await aware();show(1n,'a');save(1n,1n,'a');const at=Date.now()
  await e.until(()=>a.got.length===2,'both');assert.ok(Date.now()-at<200);await e.close()
})
test('a writer cannot forge shown, saved or withdrawn frames',async()=>{
  const e=await edge(),{aware}=early(e),a=await aware(),w=await e.join(e.grant(1,1))
  for(const kind of [0n,1n,2n,3n])w.send(Buffer.concat([word(kind<<62n|5n),word(5n)]))
  w.send(Buffer.from('x'));await e.until(()=>a.got.length===5,'live')
  assert.ok(a.got.every(m=>m.readBigUInt64LE()===0n));await e.close()
})
test('a slow reader joining the early mode in the middle of a large edit stays whole',async()=>{
  const e=await edge(),{show,save}=early(e),body='z'.repeat(120000),p=await e.join(e.grant(1,3));await e.until(()=>e.up.length===1,'open')
  p._socket.pause();for(let k=1n;k<=12n;k++){save(k,k,body);await sleep(2)}
  e.put('W',e.up[0].id);show(99n,'s');save(99n,13n,'s');await sleep(30);p._socket.resume()
  await e.until(()=>p.got.length===14,'all');assert.deepEqual(p.got.slice(0,12).map(m=>[Number(m.readBigUInt64LE()),m.length]),range(12).map(k=>[+k+1,120008]))
  assert.deepEqual(kinds(p).slice(12),[2,1]);await e.close()
})
test('bad cursors are refused and returning adds no rights',async()=>{
  const e=await edge()
  for(const after of ['','x','-1','1x','99999999999999999999999'])await assert.rejects(e.join(e.grant(1),false,false,after),after)
  const viewer=await e.join(e.grant(1),false,false,0);viewer.send('no');await viewer.gone
  assert.equal(e.up.length,0)
  await e.close()
})
test('a ticket ends at its time and is not honoured afterwards',async()=>{
  const e=await edge(),t=e.ticket(),when=Buffer.alloc(8);when.writeBigUInt64LE(BigInt(Date.now()+1500))
  const room=Buffer.alloc(4);room.writeUInt32LE(1);e.put('G',room,Buffer.of(1),hash(t),when)
  const a=await e.join(t),b=await e.join(e.grant(1));await a.gone;await assert.rejects(e.join(t));assert.equal(b.readyState,1);await e.close()
})
test('one ticket cannot hold many connections or push others out',async()=>{
  const e=await edge({LIVE_MS:'40'}),readers=await Promise.all(Array.from({length:20},()=>e.join(e.grant(1))))
  for(let wave=0;wave<3;wave++){
    const t=e.grant(1,true),open=(await Promise.allSettled(Array.from({length:24},()=>e.join(t)))).filter(r=>r.status==='fulfilled').map(r=>r.value)
    await sleep(100);const alive=open.filter(w=>w.readyState===1);assert.equal(alive.length,16)
    for(const w of alive)for(let i=0;i<60;i++)w.send(Buffer.from('burst'))
    await sleep(300);for(const w of open)w.terminate();await sleep(50)
  }
  e.event(1,'still');await e.until(()=>readers.every(r=>r.got.includes('still')),'readers stay');assert.equal(e.stats().slow,0);await e.close()
})
test('members cannot forge saved edits, break text or switch cursors off',async()=>{
  const e=await edge({LIVE_MS:'0'}),room=Buffer.alloc(4);room.writeUInt32LE(1)
  const saved=e.ticket();e.put('G',room,Buffer.of(5),hash(saved))
  const reader=await e.join(e.grant(1)),writer=await e.join(saved),fake=Buffer.concat([Buffer.from([42,0,0,0,0,0,0,0]),Buffer.from('forged')])
  writer.send(fake);await e.until(()=>reader.got.length===1,'live');assert.equal(reader.got[0].readBigUInt64LE(),0n)
  const live=await e.join(e.grant(2)),drawer=await e.join(e.grant(2,true)),again=await e.join(e.grant(2),false,false,0)
  drawer.send('cursor');await e.until(()=>live.got.length===1,'cursor');assert.equal(live.got[0],'cursor')
  for(const bytes of [[255,254],[0xc0,0x80],[0xed,0xa0,0x80],[0xf4,0x90,0x80,0x80],[0xe2,0x82]]){
    const w=await e.join(e.grant(2,true));w._socket.write(Buffer.concat([Buffer.from([0x81,0x80|bytes.length,0,0,0,0]),Buffer.from(bytes)]));await w.gone
  }
  const text='hé € '+String.fromCodePoint(0x1f600)
  drawer.send(text);await e.until(()=>live.got.length===2,'text');assert.equal(live.got[1],text);assert.equal(again.readyState,1);await e.close()
})
test('a flood of requests stops at the relay',async()=>{
  const e=await edge(),room=Buffer.alloc(4);room.writeUInt32LE(1);const t=e.ticket();e.put('G',room,Buffer.of(2),hash(t))
  const a=await e.join(t);for(let i=0;i<600;i++)a.send('{}');await a.gone;await sleep(100)
  const passed=e.up.filter(m=>m.type==='T').length;assert.ok(passed>=60&&passed<=95,'passed '+passed);await e.close()
})
test('idle sockets cannot shut others out or keep the relay busy',async()=>{
  for(const [settings,files,most] of [[{SETUP_SHARE:'100000'},128,200],[{SETUP_SHARE:'8'},undefined,60]]){
    const e=await edge(settings,'127.0.0.1',files),idle=[],stop=new Promise(r=>setTimeout(r,2500)),old=await e.join(e.grant(1))
    for(let i=0;i<most;i++){const s=net.connect({port:e.port,host:'127.0.0.1',localAddress:'127.0.0.9'});s.on('error',()=>{});idle.push(s)}
    await sleep(300);const before=e.stats()
    for(let i=0;i<10;i++){const b=await e.join(e.grant(1));b.terminate();await sleep(100)}
    await stop;const used=e.stats().userUs+e.stats().sysUs-before.userUs-before.sysUs;if(!process.env.SANITIZED)assert.ok(used<400000,'busy '+used)
    e.event(1,'here');await e.until(()=>old.got.length===1,'member');for(const s of idle)s.destroy();await e.close()
  }
})
test('a member flooding with large compressed requests delays nobody',async()=>{
  const e=await edge(),room=Buffer.alloc(4);room.writeUInt32LE(1);const t=e.ticket();e.put('G',room,Buffer.of(2),hash(t))
  const seen=[],reader=await e.join(e.grant(2));reader.on('message',d=>seen.push(performance.now()-Number(d.toString())))
  const flood=new Worker(`const {WebSocket}=require('ws'),{workerData:w}=require('worker_threads'),{deflateRawSync:z,constants:k}=require('zlib')
    const p=z(Buffer.alloc(89999,'a'),{finishFlush:k.Z_SYNC_FLUSH}).subarray(0,-4),f=Buffer.concat([Buffer.of(0xc1,0xfe,p.length>>8,p.length&255,0,0,0,0),p]),many=Buffer.concat(Array(500).fill(f))
    ;(async()=>{for(;;){const s=new WebSocket('wss://127.0.0.1:'+w.port+'/live',{rejectUnauthorized:false,headers:{Authorization:'Bearer '+w.t}});s.on('error',()=>{});await new Promise(r=>{s.on('open',()=>s._socket.write(many));s.on('close',r)})}})()`,{eval:true,workerData:{port:e.port,t}})
  for(let i=0;i<60;i++){e.event(2,String(performance.now()));await sleep(50)}
  await flood.terminate();await e.until(()=>seen.length===60,'delivery');seen.sort((a,b)=>a-b)
  if(!process.env.SANITIZED)assert.ok(seen[56]<60,'slow '+seen[56]);await e.close()
},30000)
