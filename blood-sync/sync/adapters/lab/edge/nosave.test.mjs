import {test as plain,after,afterEach} from 'node:test'
import assert from 'node:assert/strict'
import {spawn,execFileSync} from 'node:child_process'
import {createInterface} from 'node:readline'
import {createHash,randomBytes} from 'node:crypto'
import {mkdtempSync,readFileSync,rmSync,writeFileSync} from 'node:fs'
import {tmpdir} from 'node:os'
import {join} from 'node:path'
import {once} from 'node:events'
import {connect} from 'node:tls'
import {setTimeout as sleep} from 'node:timers/promises'
import {WebSocket} from 'ws'
const dir=mkdtempSync(join(tmpdir(),'nosave-test-'))
execFileSync('openssl',['req','-x509','-newkey','ec','-pkeyopt','ec_paramgen_curve:prime256v1','-nodes','-days','1','-subj','/CN=localhost',
  '-addext','subjectAltName=IP:127.0.0.1','-keyout',dir+'/key','-out',dir+'/cert'],{stdio:'ignore'})
const ca=readFileSync(dir+'/cert'),children=new Set()
after(()=>rmSync(dir,{recursive:true}))
afterEach(()=>{for(const p of children)p.kill('SIGKILL');children.clear()})
const test=(name,f,timeout=40000)=>plain(name,{timeout},f)
const until=async(f,why)=>{for(let i=0;i<1500;i++){if(f())return;await sleep(10)}assert.fail(why)}
const person=(user,rooms,{tenant='one',device='phone',write='write',expires=Date.now()+3600000}={})=>{
  const token=randomBytes(32).toString('base64url')
  return {token,line:[createHash('sha256').update(token).digest('hex'),tenant,user,device,rooms,expires,write].join(' ')}
}
let files=0
async function serve(people,settings={}){
  const file=dir+'/access'+files++,save=list=>writeFileSync(file,list.map(p=>p.line).join('\n')+'\n');save(people)
  const p=spawn(process.env.FANOUT,[dir+'/cert',dir+'/key','0'],{stdio:['ignore','pipe','inherit'],env:{...process.env,NO_SAVE:file,...settings}})
  children.add(p);const lines=createInterface({input:p.stdout}),{port}=JSON.parse((await once(lines,'line'))[0])
  return {port,p,save,async close(){const x=once(p,'exit');p.kill('SIGTERM');assert.deepEqual(await x,[0,null])},
    async join(who,room,deflate=false){
      const ws=new WebSocket(`wss://127.0.0.1:${port}`+(room?'/v1/'+room:'/live'),{ca,perMessageDeflate:deflate,headers:{Authorization:'Bearer '+who.token}})
      const c={ws,replies:[],edits:new Map(),repeats:0,n:0};ws.on('error',()=>{});c.gone=new Promise(r=>ws.on('close',r))
      const waiting=new Map()
      ws.on('message',(d,binary)=>{
        if(binary){const seq=Number(d.readBigUInt64LE());if(c.edits.has(seq))c.repeats++;c.edits.set(seq,d.subarray(8));return}
        const m=JSON.parse(d);if(m.op==='hello'){c.hello=m;waiting.get('hello')?.(m)}else{waiting.get(m.id)?.(m);waiting.delete(m.id)}
      })
      const hello=new Promise(r=>waiting.set('hello',r));hello.catch(()=>{});await once(ws,'open');await hello
      c.raw=m=>ws.send(typeof m==='string'?m:JSON.stringify({v:1,room:c.hello.room,g:c.hello.g,...m}))
      c.ask=m=>{const id=m.id??'q'+c.n++;return Promise.race([new Promise(r=>{waiting.set(id,r);c.raw({...m,id})}),c.gone.then(()=>{throw Error('closed')})])}
      c.push=(data,id)=>c.ask({op:'push',data:Buffer.from(data).toString('base64'),...id&&{id}})
      c.pull=async(from=0)=>{const all=[];for(let at=String(from);;){const m=await c.ask({op:'pull',after:at});assert.equal(m.op,'page');c.raw({op:'applied',next:m.next});all.push(...m.deltas.map(d=>Buffer.from(d,'base64')));if(m.next===m.head)return all;at=m.next}}
      return c
    }}
}
test('edits of every size arrive once, in order, and can be read back',async()=>{
  const a=person('a','r'),b=person('b','r'),z=person('z','r',{tenant:'two'}),s=await serve([a,b,z])
  const one=await s.join(a),two=await s.join(b,'r',true),other=await s.join(a),apart=await s.join(z)
  assert.equal(one.hello.user,'a');assert.equal(one.hello.g,two.hello.g);assert.notEqual(one.hello.g,apart.hello.g)
  const sent=[1,2,3,116,117,118,119,500,504,512,4000,16000,65526,65527,65528,65536].flatMap(n=>[randomBytes(n),Buffer.alloc(n,'word ')])
  for(const [i,data] of sent.entries()){assert.equal((await one.push(data)).seq,String(i+1));if(i%8===7)await sleep(300)}
  await until(()=>two.edits.size===sent.length&&other.edits.size===sent.length,'delivery')
  for(const c of [two,other])sent.forEach((d,i)=>assert.ok(c.edits.get(i+1).equals(d)))
  assert.equal(one.edits.size,0);assert.equal(apart.edits.size,0)
  for(const c of [one,two]){const got=await c.pull();assert.equal(got.length,sent.length);got.forEach((d,i)=>assert.ok(d.equals(sent[i])))}
  assert.equal((await apart.pull()).length,0);await s.close()
})
test('a repeated edit is saved once and a changed one is refused',async()=>{
  const a=person('a','r'),b=person('b','r'),s=await serve([a,b]),one=await s.join(a),two=await s.join(b)
  assert.deepEqual([(await one.push('x','same')).seq,(await one.push('x','same')).replayed],['1',true])
  assert.equal((await one.push('y','same')).error,'conflict');assert.equal((await one.push('xx','same')).error,'conflict')
  assert.equal((await two.push('y','same')).seq,'2');assert.equal((await two.pull()).length,2)
  assert.equal((await one.ask({op:'pull',after:'9'})).error,'resync');await s.close()
})
test('access follows the file',async()=>{
  const a=person('a','r,q'),reader=person('b','r',{write:'read'}),late=person('c','r',{expires:Date.now()+2500}),old=person('d','r',{expires:1})
  const s=await serve([a,reader,late,old])
  for(const [who,room] of [[old,'r'],[a,'x'],[a,undefined],[person('e','r'),'r'],[a,'r%2F..%2Fq']])await assert.rejects(s.join(who,room))
  const one=await s.join(a,'r'),q=await s.join(a,'q'),read=await s.join(reader),soon=await s.join(late)
  assert.equal((await read.push('no')).error,'forbidden');await one.push('yes');await until(()=>read.edits.size===1,'reader');assert.equal(q.edits.size,0)
  await soon.gone
  writeFileSync(dir+'/access'+(files-1),'broken line\n');s.p.kill('SIGHUP');await sleep(200);await one.push('still here')
  s.save([a]);s.p.kill('SIGHUP');await read.gone;await assert.rejects(s.join(reader));await one.push('and here');await s.close()
})
test('hostile messages only cost the sender its connection',async()=>{
  const a=person('a','r'),b=person('b','r'),s=await serve([a,b]),watch=await s.join(b),{room,g}=watch.hello
  const good=JSON.stringify({v:1,room,g,op:'push',id:'i',data:'eA=='})
  const bad=['','{','[]','null','{}','{"v":1}',good+'x',good.replace('1','2'),good.replace('eA==','eB=='),good.replace('eA==','eA'),good.replace('eA==','===='),good.replace('eA==','====eA=='),good.replace('eA==',''),good.replace('"i"','"\\u0069"'),good.replace('"i"','"'+'i'.repeat(65)+'"'),
    good.replace('"i"','"a b"'),good.replace('push','other'),good.replace(g,'0'.repeat(32)),good.replace('{','{"v":1,'),good.replace('{','{"__proto__":"x",'),good.replace('push','applied'),JSON.stringify({v:1,room,g,op:'pull',id:'i',after:'-1'}),JSON.stringify({v:1,room,g,op:'pull',id:'i',after:'99999999999999999999'}),
    JSON.stringify({v:1,room,g,op:'push',id:'i',data:randomBytes(65539).toString('base64')}),'['.repeat(80000),'x'.repeat(95000)]
  for(const text of bad){const c=await s.join(a);c.raw(text);await c.gone}
  for(let k=0;k<150;k++){
    const c=await s.join(a),text=Buffer.from(good);for(let i=0;i<1+k%4;i++)text[Math.floor(Math.random()*text.length)]=Math.random()*256
    c.ws.send(text,{binary:k%5===0});await sleep(2);c.ws.terminate()
  }
  const flood=await s.join(a);for(let i=0;i<200;i++)flood.raw({op:'pull',id:'p'+i,after:'0'});await flood.gone
  assert.equal((await watch.push('alive')).op,'ack');await s.close()
})
test('broken requests before login do no harm',async()=>{
  const a=person('a','r'),s=await serve([a]),head=`GET /v1/r HTTP/1.1\r\nAuthorization: Bearer ${a.token}\r\nSec-WebSocket-Key: ${randomBytes(16).toString('base64')}`
  const heads=['','G','GE','GET','GET ','GET  ','GET /','GET /v1','GET /v1/','GET ?','GET /live?t=','GET /live?after=','X y','\r','Authorization: Bearer','GET /v1/r\r\nSec-WebSocket-Key:','GET /v1/r\r\nAuthorization: Bearer']
  for(let i=0;i<200;i++){const b=Buffer.from(head);for(let k=0;k<1+i%4;k++)b[Math.floor(Math.random()*b.length)]=Math.floor(Math.random()*256);heads.push(b.subarray(0,1+Math.floor(Math.random()*b.length)))}
  for(let i=0;i<heads.length;i+=20)await Promise.all(heads.slice(i,i+20).map(h=>new Promise(r=>{
    const c=connect({host:'127.0.0.1',port:s.port,ca},()=>c.write(Buffer.concat([Buffer.from(h),Buffer.from('\r\n\r\n')])));c.on('error',()=>{});c.on('close',r);c.on('data',()=>c.destroy());setTimeout(()=>c.destroy(),1500)
  })))
  assert.equal(s.p.exitCode,null);assert.equal(s.p.signalCode,null)
  assert.equal((await (await s.join(a)).push('alive')).op,'ack');await s.close()
})
test('one tenant cannot use up the memory of another',async()=>{
  const greedy=Array.from({length:6},(_,i)=>person('g'+i,'r'+i,{tenant:'greedy'})),other=person('o','r0',{tenant:'other'}),s=await serve([...greedy,other],{ROOMS_MIB:'1'})
  let refused=0
  for(const p of greedy){const c=await s.join(p);for(let k=0;k<4;k++)refused+=(await c.push(randomBytes(60000))).error==='overload'}
  assert.equal(refused,16);const c=await s.join(other);for(let k=0;k<4;k++)assert.equal((await c.push(randomBytes(60000))).op,'ack');await s.close()
})
test('memory is bounded and an empty room is forgotten',async()=>{
  const people=Array.from({length:6},(_,i)=>person('a'+i,'r'+i)),s=await serve(people,{ROOMS_MIB:'1',ROOM_IDLE_S:'1'})
  let refused=0
  const joined=await Promise.all(people.map(p=>s.join(p)))
  for(const c of joined)for(let k=0;k<5;k++)refused+=(await c.push(randomBytes(60000))).error==='overload'
  assert.ok(refused>=12&&refused<=16,'refused '+refused)
  const {g}=joined[0].hello;joined[0].ws.close();await sleep(7500)
  const again=await s.join(people[0]);assert.notEqual(again.hello.g,g);assert.equal((await again.pull()).length,0)
  assert.equal((await joined[1].pull()).length,4);await s.close()
})
for(const lanes of [1,3])test('dropped connections lose and repeat nothing, '+lanes+' threads',async()=>{
  const people=Array.from({length:24},(_,i)=>person('u'+i,'r'+i%4)),s=await serve(people,{LANES:String(lanes)}),told=new Map()
  await Promise.all(people.map(async(who,i)=>{
    let c=await s.join(who,undefined,i%2>0)
    for(let k=0;k<40;k++){
      const id=`e${i}-${k}`,data=`${id} `+'text '.repeat(k*7)
      for(;;)try{
        const sent=c.push(data,id);if(Math.random()<.2)c.ws.terminate()
        const r=await sent;assert.equal(r.op,'ack');told.set(id,[i%4,Number(r.seq),data]);break
      }catch(e){assert.equal(e.message,'closed');c=await s.join(who,undefined,i%2>0)}
      await sleep(25+Math.random()*20)
    }
  }))
  assert.equal(told.size,960)
  for(let r=0;r<4;r++){const all=(await (await s.join(people[r])).pull()).map(String);assert.equal(all.length,240)
    for(const [room,seq,data] of told.values())if(room===r)assert.equal(all[seq-1],data)}
  await s.close()
})
