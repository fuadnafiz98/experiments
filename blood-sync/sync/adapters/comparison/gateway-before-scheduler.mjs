import {admission} from './admission.mjs'
import https from 'node:https'
import {createHash,timingSafeEqual,randomUUID} from 'node:crypto'
import {once} from 'node:events'
import {WebSocketServer,WebSocket} from 'ws'

export const digest = s => createHash('sha256').update(s).digest('hex')
const scoped = (...fields) => digest(JSON.stringify(fields))
const valid = s => typeof s === 'string' && /^[A-Za-z0-9_-]{1,64}$/.test(s)
export function policy(entries){
  const access=new Map()
  for(const entry of entries){
    const {hash,tenant,user,device,rooms,expires,write}=entry
    if(!/^[a-f0-9]{64}$/.test(hash)||access.has(hash)||![tenant,user,device].every(valid)||
       !Array.isArray(rooms)||!rooms.every(valid)||!Number.isSafeInteger(expires)||typeof write!=='boolean')
      throw Error('bad access policy')
    access.set(hash,{tenant,user,device,rooms:new Set(rooms),expires,write})
  }
  return access
}
export function binary(s,max=65536){
  if(typeof s!=='string'||s.length>Math.ceil(max/3)*4)throw Error('size')
  const b=Buffer.from(s,'base64')
  if(!b.length||b.length>max||b.toString('base64')!==s)throw Error('encoding')
  return b
}
export function gateway({store,key,cert,entries,metricsToken,trace=()=>{},limit=16*1024*1024,capacity=12000,catchupBytes=4096,writable=()=>true,telemetry=()=>({})}){
  if(!Number.isInteger(catchupBytes)||catchupBytes<4096||catchupBytes>16384)throw Error('invalid catch-up page size')
  let acl=policy(entries),draining=false,queued=0,output=0,waiting=0
  const topics=new Map(),groups=new Map(),active=new Set()
  const tenants=new Map(),buckets=Array.from({length:150},()=>new Set())
  let slot=0,noticeBytes=0,noticePeers=0
  const notices=[],reads=new Map()
  const counters={opened:0,denied:0,revoked:0,offered:0,admitted:0,committed:0,replayed:0,
    rejected:0,conflicts:0,slow:0,pulled:0,storeReads:0,sharedPulls:0,applied:0,notified:0,storageErrors:0,sharedCommits:0,noticeOverflow:0,
    liveSent:0,liveDropped:0,sentBytes:0,overload:0}
  const bounds=[1,2,5,10,20,50,100,200,500,1000,2500,5000,15000,Infinity]
  const times=bounds.map(()=>0)
  function stats(){
    let oldest=0
    for(const job of active)oldest=Math.max(oldest,performance.now()-job.start)
    let oldestPageMs=0
    for(const ws of wss.clients)if(ws.session?.page)oldestPageMs=Math.max(oldestPageMs,Date.now()-ws.session.pageAt)
    return {...telemetry(),...gate.stats(),noticeBytes,noticePeers,heartbeatPeers:buckets.reduce((n,b)=>n+b.size,0),oldestPageMs,...counters,connections:wss.clients.size,queued,output,waiting,oldestMs:Math.round(oldest),
      rss:process.memoryUsage().rss,commitMs:bounds.map((n,i)=>[String(n),times[i]])}
  }
  function auth(req){
    const v=req.headers.authorization
    return v?.startsWith('Bearer ')?digest(v.slice(7)):''
  }
  const server=https.createServer({key,cert,minVersion:'TLSv1.3',handshakeTimeout:8000,headersTimeout:10000,requestTimeout:12000},(req,res)=>{
    if(req.url==='/metrics'&&metricsToken&&timingSafeEqual(Buffer.from(auth(req)||'0'.repeat(64)),Buffer.from(digest(metricsToken)))){
      res.writeHead(200,{'content-type':'application/json'});res.end(JSON.stringify(stats()))
    }else if(req.url==='/ready'){
      res.writeHead(!draining&&writable()&&store.healthy!==false&&queued<limit*.9?200:503);res.end()
    }else{res.writeHead(404);res.end()}
  })
  const gate=admission(server,capacity)
  const listener=gate.listener
  server.on('secureConnection',socket=>{
    socket.setMaxSendFragment(2048)
    // The TCP gate owns listen(), so bound time to the first complete header here.
    const expiry=setTimeout(()=>socket.destroy(),10000)
    const clear=()=>clearTimeout(expiry)
    socket.once('close',clear)
    socket.releaseDeadline=()=>{clear();socket.off('close',clear);delete socket.releaseDeadline}
  })
  server.prependListener('request',(req,res)=>{
    req.socket.releaseDeadline?.()
    res.shouldKeepAlive=false
  })
  const wss=new WebSocketServer({noServer:true,maxPayload:90000,perMessageDeflate:false})
  function authorized(s){
    return s.ws.readyState===WebSocket.OPEN&&acl.get(s.hash)===s.actor&&s.actor.expires>Date.now()
  }
  function envelope(s,msg){return {v:1,room:s.room,g:s.g,...msg}}
  function send(s,msg,live=false){
    if(!authorized(s))return
    const text=Buffer.isBuffer(msg)?msg:JSON.stringify(envelope(s,msg))
    const n=Buffer.byteLength(text)
    if(s.ws.bufferedAmount+n>(live?4096:196608)||output+n>limit){
      if(live){counters.liveDropped++;return}
      counters.slow++;s.ws.terminate();return
    }
    output+=n;counters.sentBytes+=n
    s.ws.send(text,{binary:false},err=>{output-=n;if(err)s.ws.terminate()})
  }
  // One encoded payload per notice. Cap both retained bytes and outstanding
  // deliveries. Yield between slices to service storage replies and heartbeats.
  function deliver(){
    let budget=128
    while(notices.length&&budget>0){
      const job=notices[0]
      while(budget>0&&job.remaining>0){
        const {value:peer,done}=job.peers.next()
        if(done||peer.ordinal>job.through)break
        budget--;job.remaining--;noticePeers--
        if(authorized(peer)){send(peer,job.text);counters.notified++}
      }
      if(!budget&&job.remaining)break
      noticeBytes-=job.text.length;noticePeers-=job.remaining
      notices.shift()
    }
    if(notices.length)setImmediate(deliver)
  }
  function fanout(s,msg,live=false){
    const peers=topics.get(s.topic)
    if(!peers?.size)return
    const text=Buffer.from(JSON.stringify(envelope(s,msg)))
    if(live){
      for(const peer of peers){
        if(peer===s)continue
        counters.liveSent++;send(peer,text,true)
      }
      return
    }
    if(noticeBytes+text.length>4194304||noticePeers+peers.size>65536){
      // Receipts are already durable. Clients repair missed hints by polling.
      counters.noticeOverflow+=peers.size
      return
    }
    noticeBytes+=text.length;noticePeers+=peers.size
    notices.push({text,peers:peers.values(),remaining:peers.size,through:counters.opened})
    if(notices.length===1)setImmediate(deliver)
  }
  function reject(s,id,error){
    counters.rejected++
    if(error==='overload')counters.overload++
    send(s,{op:'error',id,error})
  }
  function finish(j){
    const tenant=j.s.actor.tenant,remaining=tenants.get(tenant)-j.cost
    if(remaining)tenants.set(tenant,remaining)
    else tenants.delete(tenant)
    queued-=j.cost;waiting--;j.s.busy=false;active.delete(j)
  }
  async function commit(jobs,depth=0){
    const batch=[]
    for(const j of jobs){
      if(authorized(j.s)&&j.s.actor.write)batch.push(j)
      else finish(j)
    }
    if(!batch.length)return
    if(!writable()){
      for(const j of batch){finish(j);reject(j.s,j.id,'unavailable')}
      return
    }
    let receipts
    try{
      if(store.appendRooms&&batch.length>1){
        receipts=await store.appendRooms(batch.map(j=>[j.s.topic,j.key,j.data]))
        counters.sharedCommits++
      }else receipts=await store.append(batch[0].s.topic,batch.map(j=>[j.key,j.data]))
    }catch(e){
      if(e.message==='conflict'&&batch.length>1&&depth<6){
        const half=Math.floor(batch.length/2)
        await commit(batch.slice(0,half),depth+1)
        await commit(batch.slice(half),depth+1)
        return
      }
      const conflict=e.message==='conflict'
      if(!conflict)counters.storageErrors++
      for(const j of batch){
        if(conflict)counters.conflicts++
        finish(j);reject(j.s,j.id,conflict?'conflict':'unavailable')
      }
      return
    }
    const fresh=new Map()
    for(const [i,j] of batch.entries()){
      const ack=receipts[i],elapsed=performance.now()-j.start
      times[bounds.findIndex(v=>elapsed<=v)]++
      counters[ack.replayed?'replayed':'committed']++
      trace({trace:j.trace,stage:'committed',ms:elapsed,replayed:ack.replayed})
      finish(j)
      send(j.s,{op:'ack',id:j.id,seq:String(ack.seq),replayed:ack.replayed})
      if(!ack.replayed){
        const {topic}=j.s
        const msg=fresh.get(topic)
        if(msg)msg.frame={op:'changed',head:String(ack.seq)}
        else fresh.set(topic,{s:j.s,frame:{op:'event',after:String(ack.seq-1n),next:String(ack.seq),data:j.data.toString('base64')}})
      }
    }
    for(const {s,frame} of fresh.values())fanout(s,frame)
  }
  function enqueue(s,id,data){
    counters.offered++
    if(!writable())return reject(s,id,'unavailable')
    const cost=data.length+384
    const usage=(tenants.get(s.actor.tenant)??0)+cost
    if(noticeBytes>3145728||noticePeers>49152||queued+cost>limit||waiting>=12000||usage>4*1024*1024)return reject(s,id,'overload')
    tenants.set(s.actor.tenant,usage)
    const job={s,id,data,cost,key:scoped(s.actor.user,s.actor.device,id),trace:randomUUID(),start:performance.now()}
    queued+=cost;waiting++;s.busy=true;active.add(job);counters.admitted++
    trace({trace:job.trace,stage:'admitted'})
    const bucket=store.appendRooms?s.route:s.topic
    let group=groups.get(bucket)
    if(!group){
      group=[];groups.set(bucket,group)
      setImmediate(async()=>{
        groups.delete(bucket)
        for(let i=0;i<group.length;){
          let bytes=0,first=i
          while(i<group.length&&i-first<64&&bytes+group[i].data.length<=1048576)bytes+=group[i++].data.length
          await commit(group.slice(first,i))
        }
      })
    }
    group.push(job)
  }
  async function handle(s,m){
    if(!authorized(s)||draining||(store.serving??store.healthy)===false||store.available?.(s.route)===false){s.ws.terminate();return}
    if(!m||m.v!==1||m.room!==s.room||m.g!==s.g){s.ws.close(4009,'resync');return}
    const now=Date.now()
    s.tokens=Math.min(60,s.tokens+(now-s.last)*.03);s.last=now
    if(--s.tokens<0){s.ws.close(4008,'rate');return}
    if(m.op==='applied'){
      if(s.page!==m.next||!s.page)throw Error('unexpected cursor')
      s.page=null;counters.applied++;return
    }
    if(m.op==='live'){
      if(!s.actor.write)throw Error('read only')
      const data=binary(m.data,2048)
      fanout(s,{op:'live',source:s.source,data:data.toString('base64')},true);return
    }
    if(!valid(m.id))throw Error('id')
    if(s.busy||s.page)return reject(s,m.id,'busy')
    if(m.op==='push'){
      if(!s.actor.write)return reject(s,m.id,'forbidden')
      enqueue(s,m.id,binary(m.data));return
    }
    if(m.op!=='pull'||typeof m.after!=='string'||! /^(0|[1-9][0-9]{0,18})$/.test(m.after))throw Error('cursor')
    // Only batch requests received BEFORE dispatch. A later pull may follow
    // a new commit and must never join a read that already took its snapshot.
    const key=JSON.stringify([s.topic,s.g,m.after])
    let group=reads.get(key)
    const cost=group?1024:65549
    if(queued+cost>limit)return reject(s,m.id,'overload')
    if(!group){
      group={peers:[],cost:0}
      reads.set(key,group)
      setImmediate(()=>flushRead(key,group,s.topic,m.after))
    }else counters.sharedPulls++
    s.busy=true
    queued+=cost
    group.cost+=cost
    group.peers.push({s,id:m.id})
    if(group.peers.length===64)reads.delete(key)
  }
  async function flushRead(key,group,topic,after){
    if(reads.get(key)===group)reads.delete(key)
    try{
      let frame
      try{
        counters.storeReads++
        const cursor=BigInt(after),page=await store.pull(topic,cursor)
        // Preserve the small live page. Larger backlog replies are opt-in
        // and only used when there is headroom for the entire read group.
        const budget=page.head-cursor>=32n && output+2*catchupBytes*group.peers.length<limit/2
          ? catchupBytes : 4096
        const deltas=[]
        let size=0
        for(const d of page.deltas){
          if(size+d.length+4>budget&&deltas.length)break
          deltas.push(d.toString('base64'));size+=d.length+4
        }
        frame={op:'page',after,next:String(cursor+BigInt(deltas.length)),head:String(page.head),deltas}
      }catch(e){
        counters.storageErrors++
        for(const {s,id} of group.peers)if(authorized(s))reject(s,id,e.message==='cursor ahead'?'resync':'unavailable')
        return
      }
      for(const {s,id} of group.peers){
        if(!authorized(s))continue
        s.page=frame.next;s.pageAt=Date.now()
        counters.pulled++
        try{send(s,{...frame,id})}catch{s.ws.terminate()}
      }
    }finally{
      for(const {s} of group.peers)s.busy=false
      queued-=group.cost
    }
  }
  server.on('upgrade',(req,socket,head)=>{
    socket.releaseDeadline?.()
    socket.on('error',()=>socket.destroy())
    const hash=auth(req),actor=acl.get(hash),room=req.url.match(/^\/v1\/([A-Za-z0-9_-]{1,64})$/)?.[1]
    if(draining||wss.clients.size>=capacity||!actor||actor.expires<=Date.now()||!actor.rooms.has(room)||(store.serving??store.healthy)===false){
      counters.denied++;socket.end('HTTP/1.1 403 Forbidden\r\nConnection: close\r\n\r\n');return
    }
    const topic=scoped(actor.tenant,room),route=store.route(topic),g=store.generations[route]
    if(store.available?.(route)===false){socket.end('HTTP/1.1 503 Service Unavailable\r\nConnection: close\r\n\r\n');return}
    wss.handleUpgrade(req,socket,head,ws=>{
      const s={ws,hash,actor,room,topic,route,g,ordinal:counters.opened+1,alive:true,tokens:60,last:Date.now(),source:randomUUID()}
      ws.session=s
      const bucket=buckets[counters.opened%buckets.length]
      bucket.add(ws)
      if(!topics.has(topic))topics.set(topic,new Set())
      topics.get(topic).add(s);counters.opened++
      ws.on('pong',()=>s.alive=true)
      ws.on('error',()=>ws.terminate())
      ws.on('close',()=>{
        bucket.delete(ws)
        const peers=topics.get(topic);peers.delete(s)
        if(!peers.size)topics.delete(topic)
      })
      ws.on('message',(buf,isBinary)=>{
        try{
          if(isBinary)throw Error('expected text')
          handle(s,JSON.parse(buf)).catch(()=>ws.close(1008,'invalid request'))
        }catch{ws.close(1008,'invalid frame')}
      })
      send(s,{op:'hello',tenant:actor.tenant,user:actor.user,device:actor.device})
    })
  })
  const beat=setInterval(()=>{
    // Distribute keepalives so one tick does not schedule 10,000 TLS writes.
    const bucket=buckets[slot]
    slot=(slot+1)%buckets.length
    for(const ws of bucket){
      const s=ws.session
      if(!authorized(s)||!s.alive||(s.page&&Date.now()-s.pageAt>30000)){ws.terminate();continue}
      s.alive=false;ws.ping()
    }
  },100)
  return {
    server:listener,stats,
    async listen(port=0,host='127.0.0.1'){listener.listen(port,host);await once(listener,'listening');return listener.address().port},
    reload(entries){
      const next=policy(entries)
      for(const [hash,a] of next){
        const b=acl.get(hash)
        if(b&&a.user===b.user&&a.device===b.device&&a.tenant===b.tenant&&a.expires===b.expires&&a.write===b.write&&
          a.rooms.size===b.rooms.size&&[...a.rooms].every(r=>b.rooms.has(r)))next.set(hash,b)
      }
      acl=next
      for(const ws of wss.clients)if(!authorized(ws.session)){counters.revoked++;ws.terminate()}
    },
    async stop(){
      draining=true;clearInterval(beat)
      gate.stop()
      const until=Date.now()+5000
      while((queued||output||noticeBytes)&&Date.now()<until)await new Promise(r=>setTimeout(r,10))
      for(const ws of wss.clients)ws.terminate()
      gate.destroy();wss.close()
    }
  }
}
