import {test as plain,after,afterEach} from 'node:test'
import assert from 'node:assert/strict'
import tls from 'node:tls'
import {spawn,execFileSync} from 'node:child_process'
import {createInterface} from 'node:readline'
import {createHash,randomBytes} from 'node:crypto'
import {mkdtempSync,readFileSync,rmSync} from 'node:fs'
import {tmpdir} from 'node:os'
import {join} from 'node:path'
import {once} from 'node:events'
import {setTimeout as sleep} from 'node:timers/promises'
import {deflateRawSync,constants} from 'node:zlib'
import {WebSocket} from 'ws'
const dir=mkdtempSync(join(tmpdir(),'fanout-test-'))
execFileSync('openssl',['req','-x509','-newkey','ec','-pkeyopt','ec_paramgen_curve:prime256v1','-nodes','-days','1','-subj','/CN=localhost',
  '-addext','subjectAltName=IP:127.0.0.1','-keyout',dir+'/key','-out',dir+'/cert'],{stdio:'ignore'})
const ca=readFileSync(dir+'/cert')
after(()=>rmSync(dir,{recursive:true}))
const children=new Set()
afterEach(()=>{for(const p of children)p.kill('SIGKILL');children.clear()})
const test=(name,f)=>plain(name,{timeout:15000},f)
const closed=s=>new Promise(r=>s.on('close',r))
const hash=t=>createHash('sha256').update(t).digest()
async function edge(settings={},address='127.0.0.1'){
  const p=spawn(process.env.FANOUT,[dir+'/cert',dir+'/key','0',address],{stdio:['pipe','pipe','inherit','pipe'],env:{...process.env,STATS:'100',TUNNEL_FD:'3',...settings}})
  const up=[];let held=Buffer.alloc(0)
  p.stdio[3].on('data',d=>{held=Buffer.concat([held,d]);while(held.length>=4&&held.length>=4+held.readUInt32LE()){const n=held.readUInt32LE(),b=held.subarray(4,4+n);up.push({type:String.fromCharCode(b[0]),id:Buffer.from(b.subarray(1,9)),body:Buffer.from(b.subarray(9))});held=held.subarray(4+n)}})
  children.add(p)
  const lines=createInterface({input:p.stdout});let last={}
  const {port}=JSON.parse((await once(lines,'line'))[0])
  lines.on('line',l=>last=JSON.parse(l))
  const put=(type,...parts)=>{const b=Buffer.concat(parts),h=Buffer.alloc(5);h.writeUInt32LE(b.length+1);h[4]=type.charCodeAt();p.stdin.write(Buffer.concat([h,b]))}
  const u32=n=>{const b=Buffer.alloc(4);b.writeUInt32LE(n);return b}
  const e={port,p,up,answer(id,text){put('A',id,Buffer.from(text))},cut(id){put('K',id)},stats:()=>last,
    grant(room,write=false){const t=randomBytes(32).toString('base64url');put('G',u32(room),Buffer.of(Number(write)),hash(t));return t},
    revoke(t){put('X',hash(t))},
    event(room,data,op=1){put('E',u32(room),Buffer.of(op),Buffer.from(data))},
    async join(token,query,deflate=false){
      const ws=new WebSocket(`${settings.BEHIND_PROXY?'ws':'wss'}://127.0.0.1:${port}/live`+(query?'?t='+token:''),{ca,perMessageDeflate:deflate,headers:query?{}:{Authorization:'Bearer '+token}})
      ws.got=[];ws.on('message',(d,binary)=>ws.got.push(binary?d:d.toString()));ws.on('error',()=>{})
      ws.gone=closed(ws);await once(ws,'open');return ws
    },
    async until(f,why){for(let i=0;i<600;i++){if(f())return;await sleep(10)}assert.fail(why+' '+JSON.stringify(last))},
    async close(){const x=once(p,'exit');p.stdin.end();assert.equal((await x)[0],0)}}
  return e
}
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
})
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
  for(const n of sizes){const b=randomBytes(n);sent.push(b);e.event(0,b,2);const t=randomBytes(9);sent.push(t);e.event(0,t,2);e.event(1,'s')}
  await e.until(()=>peers.every((p,i)=>p.got.length===(i%2?sizes.length:sent.length)),'delivery')
  peers.forEach((p,i)=>{if(i%2===0)p.got.forEach((b,k)=>assert.ok(b.equals(sent[k]),'event '+k))})
  await e.close()
})
test('a paused reader resumes in the middle of a large event',async()=>{
  const e=await edge(),slow=await e.join(e.grant(1)),fast=await e.join(e.grant(1)),sent=[]
  slow._socket.pause()
  for(let i=0;i<14;i++){const b=randomBytes(100000);sent.push(b);e.event(1,b,2)}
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
  const body=randomBytes(90000)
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
  for(const n of [1,511,512,513,6000,16000,65536,130000]){sent.push(Buffer.from(text(n)));sent.push(randomBytes(n))}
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
