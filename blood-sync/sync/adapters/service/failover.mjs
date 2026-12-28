import {execFileSync} from 'node:child_process'
import {mkdtempSync,appendFileSync,rmSync,readFileSync,existsSync,mkdirSync} from 'node:fs'
import {tmpdir} from 'node:os'
import {join} from 'node:path'
import {setTimeout as sleep} from 'node:timers/promises'
import {strict as assert} from 'node:assert'
import {inspect,classify} from './observe-ha.mjs'
import {Replicated} from './pg.mjs'
import {credential,fixture} from './fixture.mjs'
import {Session} from './client.mjs'
import {digest} from './gateway.mjs'

const split=process.argv.includes('--split')
const root=mkdtempSync(join(tmpdir(),'sync-ha-'))
const dir=i=>join(root,'node'+i), port=i=>16110+i
const exec=(file,args)=>execFileSync(file,args,{encoding:'utf8',timeout:40000,stdio:['ignore','pipe','inherit']}).trim()
function ctl(i,...args){return exec('pg_ctl',['-D',dir(i),'-w','-t','25',...args])}
const sql=(i,q)=>exec('psql',['-XAt','-v','ON_ERROR_STOP=1','-h',root,'-U','postgres','-p',String(port(i)),'-c',q])
const config=i=>({host:root,port:port(i),database:'postgres',user:'postgres'})
function start(i){
  ctl(i,'-l',join(root,'pg'+i+'.log'),'-o',`-p ${port(i)} -k ${root}`,'start')
}
function standby(primary,other){
  const conn=`host=${root} port=${port(primary)} user=postgres application_name=standby`
  exec('pg_basebackup',['-d',conn,'-D',dir(other),'-X','stream','-R','--checkpoint=fast'])
  start(other)
  for(let n=0;n<100;n++){
    if(sql(primary,"SELECT count(*) FROM pg_stat_replication WHERE sync_state='sync' AND application_name='standby'")==='1')return
    exec('sleep',['0.1'])
  }
  throw Error('replica not synchronized')
}
function powerOff(i){ctl(i,'-m','immediate','stop')}
const room=digest('team'),k=digest('request'),body=Buffer.from('first')
const actor=credential('pilot')
async function viaTls(store,replayed){
  const f=await fixture([actor],{store})
  try{
    const peer=await Session.connect({url:f.url,ca:f.ca,room:'chat',token:actor.token})
    const ack=await peer.request({op:'push',id:'offline1',data:'AA=='})
    assert.equal(ack.replayed,replayed)
    assert.equal(ack.seq,'1')
    const page=await peer.request({op:'pull',after:'0'})
    assert.deepEqual(page.deltas,['AA=='])
    peer.close()
  }finally{await f.close()}
}
let store
try{
  exec('initdb',['-D',dir(1),'-U','postgres','--auth-local=trust','--auth-host=reject','--no-locale','--encoding=UTF8'])
  appendFileSync(join(dir(1),'postgresql.conf'),`
listen_addresses=''
unix_socket_permissions=0700
shared_buffers=16MB
max_connections=16
wal_level=replica
fsync=on
synchronous_commit=local
synchronous_standby_names='standby'
`)
  start(1)
  sql(1,readFileSync(new URL('./postgres.sql',import.meta.url),'utf8'))
  const generation=sql(1,'SELECT generation FROM sync_authority')
  await assert.rejects(Replicated.open(config(1),generation,1),/authority/)
  standby(1,2)
  const probe=async(a,b)=>classify(await Promise.all([inspect(config(a)),inspect(config(b))]),generation)
  assert.equal((await probe(1,2)).status,'single-candidate')
  store=await Replicated.open(config(1),generation,1)
  await assert.rejects(Replicated.open(config(1),generation,1),/owner exists/)
  assert.equal((await store.append(room,[[k,body]]))[0].seq,1n)
  await assert.rejects(store.append(room,[[digest('other'),body],[k,Buffer.from('different')]]),/conflict/)
  assert.equal((await store.pull(room)).head,1n)
  powerOff(2)
  await assert.rejects(store.append(room,[[digest('denied'),body]]),/authority/)
  await store.close()
  start(2)
  for(let n=0;n<100&&sql(1,"SELECT count(*) FROM pg_stat_replication WHERE sync_state='sync'")!=='1';n++)await sleep(100)
  store=await Replicated.open(config(1),generation,1)
  await viaTls(store,false)
  const final=[digest('final'),Buffer.from('committed before crash')]
  assert.equal((await store.append(room,[final]))[0].seq,2n)
  const startTime=Date.now()
  if(split){
    // Disposable private Unix sockets only. Exercise a dual-primary interval
    // without enabling a replacement synchronous standby on either side.
    ctl(2,'promote')
    assert.equal(sql(1,'SELECT pg_is_in_recovery()'),'f')
    assert.equal(sql(2,'SELECT pg_is_in_recovery()'),'f')
    for(let n=0;n<100&&sql(1,'SELECT count(*) FROM pg_stat_replication')!=='0';n++)await sleep(50)
    assert.equal(sql(1,'SELECT count(*) FROM pg_stat_replication'),'0')
    const observation=await probe(1,2)
    assert.equal(observation.status,'multiple-primaries')
    assert.equal(observation.eligible,0)
    await assert.rejects(store.append(room,[[digest('stale'),body]]),/authority/)
    await assert.rejects(Replicated.open(config(2),generation,1),/authority/)
    assert.equal(sql(1,'SELECT count(*) FROM sync_events'),'3')
    assert.equal(sql(2,'SELECT count(*) FROM sync_events'),'3')
    await store.close()
    powerOff(1)
  }else{
    powerOff(1)
    await assert.rejects(store.append(room,[[digest('stale'),body]]))
    await store.close()
    ctl(2,'promote')
  }
  // Only after hard fencing and confirming the acknowledged tail on the survivor.
  assert.equal(sql(2,'SELECT max(seq) FROM sync_events'),'2')
  sql(2,'UPDATE sync_authority SET term=term+1')
  await assert.rejects(Replicated.open(config(2),generation,2),/authority/)
  standby(2,3)
  assert.equal((await probe(2,3)).status,'single-candidate')
  await assert.rejects(Replicated.open(config(2),generation,1),/authority/)
  store=await Replicated.open(config(2),generation,2)
  const replay=await store.append(room,[[k,body],final])
  assert.deepEqual(replay,[{seq:1n,replayed:true},{seq:2n,replayed:true}])
  assert.deepEqual((await store.pull(room)).deltas,[body,final[1]])
  assert.equal((await store.append(room,[[digest('new'),body]]))[0].seq,3n)
  await viaTls(store,true)
  // The old holder must lose permission on its next transaction even if
  // its PostgreSQL connection and advisory lock both remain alive.
  sql(2,'UPDATE sync_authority SET term=term+1')
  await assert.rejects(store.append(room,[[digest('expired-term'),body]]),/authority/)
  assert.equal(sql(2,'SELECT max(seq) FROM sync_events'),'3')
  console.log(JSON.stringify({passed:true,split,liveStaleTermRejected:true,recoveryMs:Date.now()-startTime,replicasRebuilt:1,receiptsRecovered:3,next:3,tlsResumed:true}))
}finally{
  await store?.close().catch(()=>{})
  for(const i of [3,2,1])if(existsSync(join(dir(i),'postmaster.pid')))powerOff(i)
  rmSync(root,{recursive:true})
}
