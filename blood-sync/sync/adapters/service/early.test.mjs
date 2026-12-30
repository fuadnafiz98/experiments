import {test} from 'node:test'
import assert from 'node:assert/strict'
import {setTimeout as sleep} from 'node:timers/promises'
import {fixture,credential} from './fixture.mjs'
import {Tail} from './early.mjs'

async function room(t,options={}){
  const log=[],writer=credential('ann'),other=credential('bob')
  const early={show:(_,tag,data)=>log.push(['show',tag,String(data)]),withdraw:(_,tag)=>log.push(['withdraw',tag]),
    saved:(_,tag,seq,data,replayed)=>log.push(['saved',tag,String(data),Number(seq),replayed])}
  const f=await fixture([writer,other],{window:8,gather:true,relayed:()=>true,early,...options})
  t.after(()=>f.close())
  const join=who=>{
    const answers=[],link=f.app.attach(who.entry.hash,'chat',{reply:m=>answers.push(JSON.parse(m)),close(){}})
    return {answers,push:(id,data)=>f.app.receive(link,JSON.stringify({v:1,g:answers[0].g,room:'chat',op:'push',id,data:Buffer.from(data).toString('base64')}))}
  }
  const hold=()=>{const held=[];for(const name of ['append','appendRooms']){const call=f.store[name].bind(f.store);f.store[name]=async(...a)=>{await new Promise((ok,no)=>held.push({ok,no}));return call(...a)}};return held}
  const until=async ok=>{for(let i=0;i<300&&!ok();i++)await sleep(10);assert.ok(ok())}
  return {...f,log,hold,until,early,a:join(writer),b:join(other),writer,other}
}
test('an edit is shown before it is saved and acknowledged only after',async t=>{
  const r=await room(t),held=r.hold()
  r.a.push('1','hi');await r.until(()=>held.length===1)
  assert.deepEqual(r.log.map(l=>l[0]),['show']);assert.equal(r.a.answers.length,1)
  held[0].ok();await r.until(()=>r.a.answers.length===2)
  assert.equal(r.a.answers[1].op,'ack');assert.deepEqual(r.log[1],['saved',r.log[0][1],'hi',1,false])
})
test('a failed save withdraws every edit it had shown',async t=>{
  const r=await room(t),held=r.hold()
  r.a.push('1','x');r.b.push('1','y');await r.until(()=>held.length)
  while(held.length){held.shift().no(Error('storage error'));await sleep(20)}
  await r.until(()=>r.a.answers.length===2&&r.b.answers.length===2)
  assert.equal(r.a.answers[1].error,'unavailable')
  const shown=r.log.filter(l=>l[0]==='show').map(l=>l[1]).sort(),gone=r.log.filter(l=>l[0]==='withdraw').map(l=>l[1]).sort()
  assert.equal(shown.length,2);assert.notEqual(shown[0],shown[1]);assert.deepEqual(gone,shown)
})
test('refused edits are never shown, and lost rights or a full disk withdraw them',async t=>{
  let writable=true
  const r=await room(t,{linger:40,writable:()=>writable})
  r.a.push('1','x');writable=false;await r.until(()=>r.a.answers.length===2)
  assert.deepEqual(r.log.map(l=>l[0]),['show','withdraw'])
  r.a.push('2','x');await r.until(()=>r.a.answers.length===3);assert.equal(r.log.length,2)
  writable=true;r.a.push('3','x');r.app.reload([r.other.entry]);await r.until(()=>r.log.length===4)
  assert.equal(r.log[3][0],'withdraw')
})
test('a repeated edit is not saved twice and a reused name cannot swap its content',async t=>{
  const r=await room(t)
  r.a.push('1','one');await r.until(()=>r.log.length===2)
  r.a.push('1','one');await r.until(()=>r.log.length===3)
  assert.deepEqual(r.log[2],['saved',undefined,'one',1,true])
  r.a.push('1','two');await r.until(()=>r.a.answers.length===4);assert.equal(r.a.answers[3].error,'conflict');assert.equal(r.log.length,3)
  const held=r.hold();r.a.push('2','one');r.a.push('2','two');await r.until(()=>held.length)
  for(let i=0;i<20;i++){while(held.length)held.shift().ok();await sleep(10)}
  await r.until(()=>r.a.answers.length===6)
  assert.deepEqual(r.log.slice(3).map(l=>[l[0],l[2]]),[['show','one'],['saved','one']])
})
test('a hook that throws loses no accounting and no other edit',async t=>{
  const r=await room(t),{show,saved}=r.early
  r.early.show=()=>{throw Error('hook')};r.a.push('1','x');await r.until(()=>r.a.answers.length===2)
  assert.equal(r.a.answers[1].op,'ack');assert.equal(r.log[0][1],undefined);r.early.show=show
  let once=true;r.early.saved=(...a)=>{if(once){once=false;throw Error('hook')}saved(...a)}
  r.a.push('2','y');r.b.push('2','z');await r.until(()=>r.a.answers.length===3&&r.b.answers.length===2)
  const s=r.app.stats();assert.deepEqual([s.queued,s.waiting,s.showing,s.hookErrors,s.shown],[0,0,0,2,2])
})
test('a shown edit is saved even if its author has just left, unless the rights are gone',async t=>{
  const r=await room(t,{linger:40}),link=r.app.attach(r.writer.entry.hash,'chat',{reply(){},close(){}}),g=r.a.answers[0].g
  r.app.receive(link,JSON.stringify({v:1,g,room:'chat',op:'push',id:'9',data:'aGk='}));link.detach()
  await r.until(()=>r.log.length===2);assert.equal(r.log[1][0],'saved')
})
test('a save whose outcome is unknown is withdrawn, then heals when the author repeats it',async t=>{
  const r=await room(t),call=r.store.append.bind(r.store);let fail=true
  r.store.append=r.store.appendRooms=async(...a)=>{const got=typeof a[0]==='string'?await call(...a):await call(a[0][0][0],a[0].map(x=>x.slice(1)));if(fail){fail=false;throw Error('worker stopped')}return got}
  r.a.push('1','x');await r.until(()=>r.a.answers.length===2);assert.deepEqual(r.log.map(l=>l[0]),['show','withdraw'])
  r.a.push('1','x');await r.until(()=>r.a.answers.length===3);assert.deepEqual(r.log.slice(2).map(l=>[l[0],l[3],l[4]]),[['show',undefined,undefined],['saved',1,true]])
})
test('random frames never make a reader differ from the store',()=>{
  const word=n=>{const b=Buffer.alloc(8);b.writeBigUInt64LE(n);return b}
  for(let seed=1;seed<=400;seed++){
    let x=seed;const roll=n=>{x=(x*1103515245+12345)%2147483648;return Math.floor(x/65536)%n}
    const store=[],got=[],tail=new Tail(),flying=new Map();let tag=1n
    const apply=(seq,data)=>{assert.equal(Number(seq),got.length+1);got.push(String(data))},take=(...b)=>tail.take(Buffer.concat(b),apply)
    const page=()=>{const at=Number(tail.cursor);tail.page(tail.cursor,store.slice(at,at+3).map(Buffer.from),BigInt(store.length),apply)}
    for(let i=0;i<80;i++){
      const act=roll(8),[first]=flying.keys(),miss=roll(6)===0
      if(act<3){flying.set(tag,'e'+tag);if(!miss)take(word(2n<<62n|tag),Buffer.from('e'+tag));tag++}
      else if(act<5&&first){store.push(flying.get(first));flying.delete(first);if(!miss)take(word(1n<<62n|BigInt(store.length)),word(first))}
      else if(act===5&&first){flying.delete(first);take(word(3n<<62n|first))}
      else if(act===6)page()
      else if(roll(8)===0)tail.lost()
      else take(Buffer.alloc(roll(8)))
    }
    for(const [t,data] of flying){store.push(data);take(word(1n<<62n|BigInt(store.length)),word(t))}
    while(Number(tail.cursor)<store.length)page()
    assert.deepEqual(got,store);tail.expire(Date.now()+30000);assert.equal(tail.shown.size,0)
  }
})
test('a reader confirms, withdraws and notices anything it missed',()=>{
  const got=[],apply=(seq,data)=>got.push([Number(seq),String(data)]),tail=new Tail()
  const word=n=>{const b=Buffer.alloc(8);b.writeBigUInt64LE(n);return b}
  const show=(tag,text)=>tail.take(Buffer.concat([word(2n<<62n|tag),Buffer.from(text)]),apply)
  const saved=(tag,seq)=>tail.take(Buffer.concat([word(1n<<62n|seq),word(tag)]),apply)
  show(5n,'a');show(6n,'b');assert.equal(got.length,0);assert.equal(tail.shown.size,2)
  saved(6n,1n);tail.take(word(3n<<62n|5n),apply);assert.deepEqual(got,[[1,'b']]);assert.equal(tail.shown.size,0)
  saved(9n,2n);assert.ok(tail.behind);show(7n,'d');saved(7n,3n);assert.equal(got.length,1)
  tail.page(1n,['c','d'].map(Buffer.from),3n,apply);assert.ok(!tail.behind);assert.deepEqual(got,[[1,'b'],[2,'c'],[3,'d']])
  saved(7n,3n);tail.take(Buffer.concat([word(3n),Buffer.from('d')]),apply);assert.equal(got.length,3)
})
test('the relay is told when access is removed, changed or added',async t=>{
  const told=[],ann=credential('ann'),bob=credential('bob'),eve=credential('eve'),r=await fixture([ann,bob],{access:(hash,entry)=>told.push([hash,entry&&[...entry.rooms]])})
  t.after(()=>r.close());r.app.reload([ann.entry,bob.entry]);assert.deepEqual(told,[])
  r.app.reload([{...bob.entry,rooms:['chat','more']},eve.entry])
  assert.deepEqual(told,[[ann.entry.hash,null],[bob.entry.hash,['chat','more']],[eve.entry.hash,['chat']]])
})
