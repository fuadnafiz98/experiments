import {DatabaseSync} from 'node:sqlite'
import {randomUUID} from 'node:crypto'
import {setTimeout as sleep} from 'node:timers/promises'
import {WebSocket} from 'ws'
import {EventEmitter} from 'node:events'
import {binary} from './gateway.mjs'
import * as Y from 'yjs'
import {unpack} from '../rooms.mjs'

const sequence=value=>typeof value==='string'&&/^(0|[1-9][0-9]{0,18})$/.test(value)&&BigInt(value)<=9223372036854775807n

export class Session extends EventEmitter {
  static async connect({url,room,token,ca}){
    if(!/^wss:\/\//.test(url)||!/^[-_A-Za-z0-9]{1,64}$/.test(room))throw Error('invalid address')
    const s=new Session()
    const ws=s.ws=new WebSocket(url+'/v1/'+room,{ca,headers:{Authorization:'Bearer '+token},
      minVersion:'TLSv1.3',handshakeTimeout:8000,perMessageDeflate:false,maxPayload:131072})
    await new Promise((resolve,reject)=>{
      const timer=setTimeout(()=>ws.terminate(),10000)
      ws.on('error',()=>ws.terminate())
      ws.on('close',code=>{
        clearTimeout(timer)
        const err=Error(code===4009?'resync':'disconnected')
        reject(err);s.pending?.fail(err);s.emit('offline')
      })
      ws.on('unexpected-response',(_,res)=>{
        reject(Error(res.statusCode===403?'denied':'unavailable'));res.destroy();ws.terminate()
      })
      ws.on('message',raw=>{
        try{
          const m=JSON.parse(raw)
          if(m.room!==room||m.v!==1)throw Error('protocol')
          if(!s.base){
            if(m.op!=='hello'||!m.g)throw Error('protocol')
            s.base={room,v:1,g:m.g}
            s.binding=JSON.stringify([m.tenant,m.user,m.device,room,m.g])
            clearTimeout(timer);resolve();return
          }
          if(m.g!==s.base.g)throw Error('generation')
          if(m.op==='event'||m.op==='changed'||m.op==='live'){s.emit(m.op,m);return}
          if(!s.pending||m.id!==s.pending.id)throw Error('unexpected response')
          if(m.op==='error')s.pending.fail(Error(m.error))
          else s.pending.ok(m)
        }catch{ws.terminate()}
      })
    })
    return s
  }
  send(payload){
    if(this.ws.readyState!==WebSocket.OPEN)throw Error('disconnected')
    this.ws.send(JSON.stringify({...payload,...this.base}))
  }
  request(payload){
    if(this.pending)throw Error('busy')
    const id=payload.id??randomUUID()
    return new Promise((resolve,reject)=>{
      const timer=setTimeout(()=>this.ws.terminate(),20000)
      const done=fn=>v=>{clearTimeout(timer);this.pending=null;fn(v)}
      this.pending={id,ok:done(resolve),fail:done(reject)}
      try{this.send({...payload,id})}catch(e){this.pending.fail(e)}
    })
  }
  close(){this.ws.terminate()}
}

// One private file per identity, room and generation. Preserve old files for
// explicit reconciliation after a restore. Never replay across a changed binding.
export class Replica {
  constructor(file,binding,nextId=randomUUID){
    this.nextId=nextId
    if(!binding)throw Error('missing binding')
    this.binding=binding
    this.db=new DatabaseSync(file)
    this.db.exec(`PRAGMA journal_mode=DELETE; PRAGMA synchronous=EXTRA;
      CREATE TABLE IF NOT EXISTS state(singleton INTEGER PRIMARY KEY CHECK(singleton=1),binding TEXT,cursor TEXT);
      CREATE TABLE IF NOT EXISTS pending(id TEXT PRIMARY KEY,data BLOB);
      CREATE TABLE IF NOT EXISTS log(seq INTEGER PRIMARY KEY,data BLOB);`)
    this.db.prepare("INSERT OR IGNORE INTO state VALUES(1,?,'0')").run(binding)
    if(this.db.prepare('SELECT binding FROM state').get().binding!==binding){this.close();throw Error('resync')}
  }
  close(){this.db.close()}
  cursor(){return this.db.prepare('SELECT cursor FROM state').get().cursor}
  enqueue(data){
    if(!(data instanceof Uint8Array)||!data.length||data.length>65536)throw Error('invalid delta')
    const id=this.nextId()
    if(typeof id!=='string'||!/^[-_A-Za-z0-9]{1,64}$/.test(id))throw Error('invalid request ID')
    this.db.prepare('INSERT INTO pending VALUES(?,?)').run(id,data)
    return id
  }
  outstanding(){return this.db.prepare('SELECT count(*) n FROM pending').get().n}
  *values(){for(const r of this.db.prepare('SELECT data FROM log ORDER BY seq').iterate())yield r.data}
  document(){
    const doc=new Y.Doc()
    for(const delta of this.values())Y.applyUpdate(doc,unpack(delta),'remote')
    return doc
  }
  apply(page){
    if(page.op!=='page'||!Array.isArray(page.deltas)||!sequence(page.head)||!sequence(page.next)||
      page.after!==this.cursor()||BigInt(page.next)!==BigInt(page.after)+BigInt(page.deltas.length)||
      BigInt(page.next)>BigInt(page.head)||(page.next===page.after&&page.head!==page.next))throw Error('invalid page')
    this.db.exec('BEGIN IMMEDIATE')
    try{
      const put=this.db.prepare('INSERT INTO log VALUES(?,?)')
      let seq=BigInt(page.after)
      for(const d of page.deltas)put.run(++seq,binary(d))
      this.db.prepare('UPDATE state SET cursor=?').run(page.next)
      this.db.exec('COMMIT')
    }catch(e){this.db.exec('ROLLBACK');throw e}
  }
  async sync(session){
    if(this.binding!==session.binding)throw Error('resync')
    const next=this.db.prepare('SELECT id,data FROM pending ORDER BY rowid LIMIT 1')
    for(let row; (row=next.get());){
      const ack=await session.request({op:'push',id:row.id,data:Buffer.from(row.data).toString('base64')})
      if(ack.op!=='ack'||ack.id!==row.id||!sequence(ack.seq)||ack.seq==='0')throw Error('invalid receipt')
      this.db.prepare('DELETE FROM pending WHERE id=?').run(row.id)
    }
    let head
    do{
      const page=await session.request({op:'pull',after:this.cursor()})
      head??=BigInt(page.head)
      this.apply(page)
      session.send({op:'applied',next:page.next})
    }while(BigInt(this.cursor())<head)
  }
  async follow(opts,signal,onChange=()=>{}){
    let delay=200
    while(!signal.aborted){
      let s
      try{
        s=await Session.connect(opts)
        let dirty=true,wake
        const update=()=>{dirty=true;wake?.()}
        for(const name of ['changed','event','offline'])s.on(name,update)
        const stop=()=>s.close()
        signal.addEventListener('abort',stop,{once:true})
        try{
          while(!signal.aborted&&s.ws.readyState===WebSocket.OPEN){
            dirty=false
            const before=this.cursor()
            await this.sync(s)
            if(before!==this.cursor())onChange(this)
            delay=200
            if(!dirty)await new Promise(r=>{const timer=setTimeout(r,5000);wake=()=>{clearTimeout(timer);r()}})
          }
        }finally{signal.removeEventListener('abort',stop)}
      }catch(e){
        if(!['disconnected','overload','busy','unavailable'].includes(e.message))throw e
      }finally{s?.close()}
      if(!signal.aborted)await sleep(Math.random()*delay)
      delay=Math.min(30000,delay*2)
    }
  }
}
