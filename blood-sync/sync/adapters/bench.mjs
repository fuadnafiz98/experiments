import {Grid,Cadence,Broadcast,Viewer} from './motion.mjs'
import {Rooms,changes,unpack,syncDoc} from './rooms.mjs'
import * as Y from 'yjs'
import assert from 'node:assert/strict'
import {mkdtemp,rm} from 'node:fs/promises'
import {tmpdir} from 'node:os'
import {join} from 'node:path'

const g=new Grid(128)
for(let i=0;i<10000;i++)g.update({id:i,x:10*(i%100),y:10*Math.floor(i/100)})
let selected=0
for(const p of g.players.values())selected+=g.nearby(p.x,p.y,64,24).length
const cast=new Broadcast(),view=new Viewer(),cadence=new Cadence()
const peer={cadence,bufferedAmount:0,send(frame){
  bytes+=frame.length
  assert.equal(view.receive(frame),'applied')
  peer.baseAck=view.base.tick
  sent++
}}
let sent=0,bytes=0
for(let tick=1;tick<=200;tick++){
  const group=g.nearby(500,500,64,24).map(p=>({...p,x:p.x+tick}))
  cast.publish(tick,group)
  cadence.feedback({rttMs:400,loss:.05,backlog:0,bytesPerSec:8000,frameBytes:177})
  cast.send(peer,50*tick)
}
assert.equal(view.players.size,24)
console.log(JSON.stringify({selected,sent,bytes,simulatedSeconds:10}))
const tmp=await mkdtemp(join(tmpdir(),'blood-scale-'))
try{
  const log=[]
  for(let room=0;room<100;room++){
    const source=new Y.Doc()
    source.getText().insert(0,'Plan: TBD')
    const seed=changes(source),vector=Y.encodeStateVector(source)
    const entries=[['seed',seed]]
    for(let user=0;user<100;user++){
      const local=new Y.Doc()
      Y.applyUpdate(local,unpack(seed))
      local.transact(()=>{
        local.getText().delete(6,3)
        local.getText().insert(6,'['+(room*100+user)+']')
      })
      entries.push(['u'+user,changes(local,vector)])
      local.destroy()
    }
    source.destroy()
    log.push(entries)
  }
  for(const shards of [1,2]){
    const store=await Rooms.open(join(tmp,String(shards)),shards)
    try{
      const loads=Array(shards).fill(0)
      const start=performance.now()
      await Promise.all(log.map(async(entries,i)=>{
        const room='document-'+i
        loads[store.route(room)]++
        const receipts=await store.append(room,entries)
        assert.equal(receipts.at(-1).seq,101n)
      }))
      const commitMs=Math.round(performance.now()-start)
      for(let i=0;i<100;i++){
        const a=new Y.Doc(),b=new Y.Doc()
        const entries=log[i]
        for(let j=entries.length-1;j>=0;j--)Y.applyUpdate(b,unpack(entries[j][1]))
        assert.equal(await syncDoc(store,'document-'+i,a),101n)
        const text=a.getText().toString()
        assert.equal(text,b.getText().toString())
        assert.equal(text.includes('TBD'),false)
        for(let j=0;j<100;j++)assert.ok(text.includes('['+(100*i+j)+']'))
        a.destroy();b.destroy()
      }
      console.log(JSON.stringify({shards,loads,commitMs,verified:10000}))
    }finally{await store.close()}
  }
}finally{await rm(tmp,{recursive:true})}
