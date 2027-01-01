import {admission} from './admission.mjs'
import {Stage} from './stage.mjs'
import https from 'node:https'
import {createHash,timingSafeEqual,randomUUID} from 'node:crypto'
import {once} from 'node:events'
import {WebSocketServer,WebSocket,Sender} from 'ws'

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
class Link{
  constructor(reply,close,links,raw){this.raw=raw;this.reply=reply;this.shut=close;this.links=links;this.readyState=WebSocket.OPEN;this.session=null}
  get bufferedAmount(){return 0}
  send(text,options,done){if(this.readyState===WebSocket.OPEN)this.reply(text);done?.()}
  detach(){
    if(this.readyState===WebSocket.CLOSED)return
    this.readyState=WebSocket.CLOSED;this.links.delete(this.session);this.gone?.(this.session)
  }
  terminate(){if(this.readyState===WebSocket.OPEN){this.detach();this.shut()}}
  close(){this.terminate()}
}
const mostPushes=32
export function gateway({snapshots=null,stageEvery=100,access=()=>{},combine=false,packed=false,gather=false,linger=0,window=1,relayed=()=>false,early=null,store,key,cert,entries,metricsToken,trace=()=>{},limit=16*1024*1024,capacity=12000,scheduler,catchupBytes=4096,writable=()=>true,telemetry=()=>({})}){
  if(!Number.isInteger(catchupBytes)||catchupBytes<4096||catchupBytes>16384)throw Error('invalid catch-up page size')
  if(!Number.isInteger(window)||window<1||window>32)throw Error('invalid push window')
  if(!Number.isFinite(linger)||linger<0||linger>50||(linger&&!gather))throw Error('invalid linger')
  const defer=scheduler?.defer??setImmediate
  const wall=scheduler?.now??Date.now
  const every=scheduler?.every??setInterval
  const cancel=scheduler?.cancel??clearInterval
  const showing=new Set(),known=new Set()
  let acl=policy(entries),draining=false,queued=0,output=0,waiting=0
  const flying=new Set(),topics=new Map(),groups=new Map(),active=new Set(),links=new Set()
  const tenants=new Map(),buckets=Array.from({length:150},()=>new Set())
  let slot=0,noticeBytes=0,noticePeers=0
  const stages=new Map()
  const pendingFrames=new Map(),notices=[],reads=new Map()
  const counters={opened:0,denied:0,revoked:0,offered:0,admitted:0,committed:0,replayed:0,
    rejected:0,conflicts:0,slow:0,pulled:0,storeReads:0,sharedPulls:0,applied:0,combined:0,notified:0,shown:0,withdrawn:0,hookErrors:0,storageErrors:0,sharedCommits:0,noticeOverflow:0,
    liveSent:0,liveDropped:0,sentBytes:0,overload:0}
  const bounds=[1,2,5,10,20,50,100,200,500,1000,2500,5000,15000,Infinity]
  const times=bounds.map(()=>0)
  function stats(){
    let oldest=0
    for(const job of active)oldest=Math.max(oldest,performance.now()-job.start)
    let oldestPageMs=0
    for(const ws of wss.clients)if(ws.session?.page)oldestPageMs=Math.max(oldestPageMs,wall()-ws.session.pageAt)
    const shown=[...stages.values()]
    return {...snapshots?.counters,stages:stages.size,stageFrames:shown.reduce((n,s)=>n+s.frames,0),stageSkipped:shown.reduce((n,s)=>n+s.skipped,0),showing:showing.size,...telemetry(),...gate.stats(),noticeBytes,noticePeers,heartbeatPeers:buckets.reduce((n,b)=>n+b.size,0),oldestPageMs,...counters,connections:wss.clients.size+links.size,queued,output,waiting,oldestMs:Math.round(oldest),
      rss:process.memoryUsage().rss,commitMs:bounds.map((n,i)=>[String(n),times[i]])}
  }
  function auth(req){
    const v=req.headers.authorization
    return v?.startsWith('Bearer ')?digest(v.slice(7)):''
  }
  // Where a client that is far behind fetches the state, and the pieces the state left behind.
  async function whole(tenant,room,schema,accept='',name,generation,head){
    if(!snapshots||!valid(room)||!valid(schema))return
    const topic=scoped(tenant,room),g=store.generations[store.route(topic)]
    const accepted=accept.split(',').map(value=>value.trim().split(';')[0]),encoding=['br','gzip'].find(kind=>accepted.includes(kind))
    if(name!==undefined){
      if(generation!==g)return
      const found=await snapshots.part(topic,schema,g,name,encoding)
      return found&&{...found,lasting:true}
    }
    return snapshots.state(topic,schema,g,encoding,/^(0|[1-9][0-9]{0,18})$/.test(head)?BigInt(head):undefined)
  }
  async function serveWhole(req,res,room,query){
    const actor=acl.get(auth(req)),params=new URLSearchParams(query)
    if(!actor||actor.expires<=wall()||!actor.rooms.has(room)){res.writeHead(403);res.end();return}
    const found=await whole(actor.tenant,room,params.get('state'),req.headers['accept-encoding'],params.get('part')??undefined,params.get('g'),params.get('head'))
    if(!found){res.writeHead(404);res.end();return}
    res.writeHead(200,{'content-type':'application/json','content-length':found.body.length,...found.encoding&&{'content-encoding':found.encoding},
      'cache-control':found.lasting?'private, max-age=31536000, immutable':'no-store',vary:'Accept-Encoding'})
    res.end(found.body)
  }
  const server=https.createServer({key,cert,minVersion:'TLSv1.3',handshakeTimeout:8000,headersTimeout:10000,requestTimeout:12000},(req,res)=>{
    const asked=req.method==='GET'&&req.url.match(/^\/v1\/([A-Za-z0-9_-]{1,64})\?(state=.*)$/)
    if(asked)serveWhole(req,res,asked[1],asked[2]).catch(()=>{counters.storageErrors++;res.headersSent?res.destroy():res.writeHead(503).end()})
    else if(req.url==='/metrics'&&metricsToken&&timingSafeEqual(Buffer.from(auth(req)||'0'.repeat(64)),Buffer.from(digest(metricsToken)))){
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
    return s.ws.readyState===WebSocket.OPEN&&acl.get(s.hash)===s.actor&&s.actor.expires>wall()
  }
  function envelope(s,msg){return {v:1,room:s.room,g:s.g,...msg}}
  function send(s,msg,live=false,wire){
    if(!authorized(s))return
    const text=wire?null:Buffer.isBuffer(msg)?msg:JSON.stringify(envelope(s,msg))
    const n=wire?.length??Buffer.byteLength(text)
    if(s.ws.bufferedAmount+n>(live?4096:196608)||output+n>limit){
      if(live){counters.liveDropped++;return}
      counters.slow++;s.ws.terminate();return
    }
    output+=n;counters.sentBytes+=n
    const done=err=>{output-=n;if(err)s.ws.terminate()}
    // Uncompressed, final server frames only. Keep the public send path for
    // individual replies and live traffic.
    if(wire)s.stream.write(wire,done)
    else s.ws.send(text,{binary:false},done)
    return true
  }
  function stageOf(topic,room,g){
    let stage=stages.get(topic)
    if(!stage){
      stage=new Stage({every:stageEvery,frame:msg=>JSON.stringify({v:1,room,g,...msg}),
        wrap:text=>Buffer.concat(Sender.frame(Buffer.from(text),{fin:true,mask:false,opcode:1,rsv1:false}))})
      stages.set(topic,stage)
    }
    return stage
  }
  function enter(s){stageOf(s.topic,s.room,s.g).join(s.actor.user)}
  function leave(s){
    const stage=stages.get(s.topic)
    stage.leave(s.actor.user,s.member)
    if(stage.idle){stage.stop();stages.delete(s.topic)}
  }
  function watch(s){
    if(s.member)return
    const raw=s.ws instanceof Link?s.ws.raw:{buffered:()=>s.ws.bufferedAmount,write:packet=>s.stream.write(packet)}
    if(!raw)return
    s.member={write(packet){
      if(!authorized(s)||raw.buffered()>65536)return false
      raw.write(packet);counters.sentBytes+=packet.length
      return true
    }}
    stages.get(s.topic).watch(s.member)
  }
  function hello(s,extra={}){
    const schema=snapshots?.schema(s.topic)
    send(s,{op:'hello',tenant:s.actor.tenant,user:s.actor.user,device:s.actor.device,batch:mostPushes,
      ...!(s.ws instanceof Link&&!s.ws.raw)&&{stage:true},...schema&&{schema,fetch:true},...early&&{early:true},...extra})
  }
  // One encoded payload per notice. Cap both retained bytes and outstanding
  // deliveries. Yield between slices to service storage replies and heartbeats.
  function deliver(){
    let budget=noticePeers>8192?384:128
    while(notices.length&&budget>0){
      const job=notices[0]
      if(pendingFrames.get(job.topic)===job)pendingFrames.delete(job.topic)
      while(budget>0&&job.remaining>0){
        const {value:peer,done}=job.peers.next()
        if(done||(peer.ordinal>job.through&&!job.aware))break
        if(peer.ordinal>job.through)continue
        if(job.aware!==undefined&&!!peer.aware!==job.aware)continue
        budget--;job.remaining--;noticePeers--
        if(send(peer,job.text,false,job.wire))counters.notified+=job.count
      }
      if(!budget&&job.remaining)break
      noticeBytes-=job.bytes;noticePeers-=job.remaining
      notices.shift()
    }
    if(notices.length)defer(deliver)
  }
  function fanout(s,msg,live=false,aware){
    const all=topics.get(s.topic),peers=aware?all?.early:all
    const count=(peers?.size??0)-(aware===false?all?.early?.size??0:0)
    if(!count)return
    const text=Buffer.from(JSON.stringify(envelope(s,msg)))
    if(live){
      for(const peer of peers){
        if(peer===s)continue
        counters.liveSent++;send(peer,text,true)
      }
      return
    }
    const wire=packed?Buffer.concat(Sender.frame(text,{fin:true,mask:false,opcode:1,rsv1:false})):null
    const bytes=wire?.length??text.length
    const lane=aware===undefined?s.topic:s.topic+aware,prior=pendingFrames.get(lane)
    // Only unstarted jobs with an identical membership snapshot may merge.
    // Send successive complete frames in one TLS write. Never wait for more.
    if(prior&&prior.through===counters.opened&&prior.group===peers&&
       prior.g===s.g&&prior.bytes+bytes<=2048&&noticeBytes+bytes<=4194304){
      prior.wire=Buffer.concat([prior.wire,wire])
      prior.count++;prior.bytes+=bytes;noticeBytes+=bytes
      counters.combined++
      return
    }
    if(noticeBytes+bytes>4194304||noticePeers+count>65536){
      // Receipts are already durable. Clients repair missed hints by polling.
      counters.noticeOverflow+=count
      return
    }
    noticeBytes+=bytes;noticePeers+=count
    const job={topic:lane,aware,g:s.g,group:peers,count:1,bytes,text:wire?null:text,wire,
      peers:peers.values(),remaining:count,through:counters.opened}
    if(wire&&combine)pendingFrames.set(lane,job)
    notices.push(job)
    if(notices.length===1)defer(deliver)
  }
  function reject(s,id,error){
    counters.rejected++
    if(error==='overload')counters.overload++
    if(s.batch?.id===id){
      s.batch.error=error==='conflict'||error==='forbidden'?error:s.batch.error??error
      settleBatch(s);return
    }
    send(s,{op:'error',id,error})
  }
  // One answer covers a whole batch. After a refusal the client sends all of it
  // again, and the edits already saved come back with their old numbers.
  function settleBatch(s){
    const batch=s.batch
    if(--batch.left)return
    s.batch=null
    if(batch.error){send(s,{op:'error',id:batch.id,error:batch.error});return}
    send(s,{op:'acks',id:batch.id,seqs:batch.seqs})
  }
  function hook(name,...args){
    try{early[name]?.(...args)}catch{counters.hookErrors++;return false}
    return true
  }
  function allowed(s){return acl.get(s.hash)===s.actor&&s.actor.expires>wall()}
  function show(j){
    if(!early)return
    const direct=!relayed(j.s.topic),peers=topics.get(j.s.topic)
    if(direct&&!peers?.early?.size)return
    const tag=BigInt('0x'+j.key.slice(0,16))>>2n,name=j.s.topic+tag
    if(showing.has(name)||known.has(name))return
    if(direct)fanout(j.s,{op:'shown',tag:String(tag),data:j.data.toString('base64')},false,true)
    else if(!hook('show',j.s.topic,tag,j.data))return
    showing.add(name);j.tag=tag;counters.shown++
  }
  function settle(j,ack){
    if(!early)return
    if(j.tag!==undefined){
      const name=j.s.topic+j.tag
      showing.delete(name)
      if(!ack)counters.withdrawn++
      else{known.add(name);if(known.size>4096)known.delete(known.values().next().value)}
    }
    if(!relayed(j.s.topic)){
      if(!topics.get(j.s.topic)?.early?.size)return
      if(ack)fanout(j.s,{op:'saved',tag:String(j.tag??''),seq:String(ack.seq)},false,true)
      else if(j.tag!==undefined)fanout(j.s,{op:'withdrawn',tag:String(j.tag)},false,true)
      return
    }
    if(ack)hook('saved',j.s.topic,j.tag,ack.seq,j.data,ack.replayed)
    else if(j.tag!==undefined)hook('withdraw',j.s.topic,j.tag)
  }
  function finish(j,ack){
    const tenant=j.s.actor.tenant,remaining=tenants.get(tenant)-j.cost
    if(remaining)tenants.set(tenant,remaining)
    else tenants.delete(tenant)
    queued-=j.cost;waiting--;j.s.busy--;active.delete(j)
    settle(j,ack)
  }
  async function commit(jobs,depth=0){
    const batch=[]
    for(const j of jobs){
      if(j.place!==undefined&&j.s.batch?.error){finish(j);reject(j.s,j.id,j.s.batch.error);continue}
      if((j.tag===undefined?authorized(j.s):allowed(j.s))&&j.s.actor.write)batch.push(j)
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
      if(early&&!conflict)for(const j of new Map(batch.map(j=>[j.s.topic,j])).values())
        if(!relayed(j.s.topic))fanout(j.s,{op:'changed',head:'0'})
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
      finish(j,ack)
      if(j.place===undefined)send(j.s,{op:'ack',id:j.id,seq:String(ack.seq),replayed:ack.replayed})
      else{j.s.batch.seqs[j.place]=String(ack.seq);settleBatch(j.s)}
      if(!ack.replayed){
        const {topic}=j.s
        const msg=fresh.get(topic)
        if(msg)msg.frame={op:'changed',head:String(ack.seq)}
        else fresh.set(topic,{s:j.s,frame:{op:'event',after:String(ack.seq-1n),next:String(ack.seq),data:j.data.toString('base64')}})
      }
    }
    for(const {s,frame} of fresh.values())if(!relayed(s.topic))fanout(s,frame,false,early?false:undefined)
  }
  async function flush(bucket){
    const group=groups.get(bucket)
    groups.delete(bucket)
    if(gather)flying.add(bucket)
    try{
      for(let i=0;i<group.length;){
        let bytes=0,first=i
        while(i<group.length&&i-first<64&&bytes+group[i].data.length<=1048576)bytes+=group[i++].data.length
        await commit(group.slice(first,i))
      }
    }finally{
      if(gather){flying.delete(bucket);if(groups.has(bucket))defer(()=>flush(bucket))}
    }
  }
  function enqueue(s,id,data,place){
    const answer=place===undefined?id:s.batch.id
    counters.offered++
    if(!writable())return reject(s,answer,'unavailable')
    const cost=data.length+384
    const usage=(tenants.get(s.actor.tenant)??0)+cost
    if(noticeBytes>3145728||noticePeers>49152||queued+cost>limit||waiting>=12000||usage>4*1024*1024)return reject(s,answer,'overload')
    tenants.set(s.actor.tenant,usage)
    const job={s,id:answer,place,data,cost,key:scoped(s.actor.user,s.actor.device,id),trace:randomUUID(),start:performance.now()}
    queued+=cost;waiting++;s.busy++;active.add(job);counters.admitted++
    trace({trace:job.trace,stage:'admitted'})
    show(job)
    const bucket=store.appendRooms?s.route:s.topic
    let group=groups.get(bucket)
    if(!group){
      group=[];groups.set(bucket,group)
      if(!flying.has(bucket)){
        if(linger){flying.add(bucket);setTimeout(()=>flush(bucket),linger)}
        else defer(()=>flush(bucket))
      }
    }
    group.push(job)
  }
  async function handle(s,m){
    if(!authorized(s)||draining||(store.serving??store.healthy)===false||store.available?.(s.route)===false){s.ws.terminate();return}
    if(!m||m.v!==1||m.room!==s.room||m.g!==s.g){s.ws.close(4009,'resync');return}
    const now=wall()
    s.tokens=Math.min(60,s.tokens+(now-s.last)*.03);s.last=now
    if(--s.tokens<0){s.ws.close(4008,'rate');return}
    if(m.op==='applied'){
      if(s.page!==m.next||!s.page)throw Error('unexpected cursor')
      s.page=null;counters.applied++;return
    }
    if(m.op==='early'&&early){
      const peers=topics.get(s.topic)
      if(s.ws instanceof Link)hook('aware',s.ws)
      else if(!s.aware&&peers?.has(s)){s.aware=true;(peers.early??=new Set()).add(s)}
      return
    }
    if(m.op==='live'){
      if(!s.actor.write)throw Error('read only')
      const data=binary(m.data,2048)
      fanout(s,{op:'live',source:s.source,data:data.toString('base64')},true);return
    }
    if(m.op==='watch'){watch(s);return}
    if(!valid(m.id))throw Error('id')
    if(s.page||s.busy>=(m.op==='push'?window:1))return reject(s,m.id,'busy')
    if(m.op==='push'){
      if(!s.actor.write)return reject(s,m.id,'forbidden')
      if(m.more===undefined){enqueue(s,m.id,binary(m.data));return}
      if(!Array.isArray(m.more)||!m.more.length||m.more.length>=mostPushes||s.busy)throw Error('batch')
      const edits=[m,...m.more].map(edit=>{
        if(!valid(edit?.id))throw Error('id')
        return [edit.id,binary(edit.data)]
      })
      if(new Set(edits.map(([id])=>id)).size!==edits.length)throw Error('id')
      s.tokens-=edits.length/32
      s.batch={id:m.id,left:edits.length,seqs:[],error:undefined}
      // Once one edit is refused, the later ones must not be saved ahead of it.
      for(const [place,[id,data]] of edits.entries()){
        if(s.batch.error)reject(s,m.id,s.batch.error)
        else enqueue(s,id,data,place)
      }
      return
    }
    if(m.op!=='pull'||typeof m.after!=='string'||! /^(0|[1-9][0-9]{0,18})$/.test(m.after))throw Error('cursor')
    if(m.schema!==undefined&&!valid(m.schema))throw Error('schema')
    if(m.fetch!==undefined&&m.fetch!==true)throw Error('fetch')
    // Only batch requests received BEFORE dispatch. A later pull may follow
    // a new commit and must never join a read that already took its snapshot.
    const key=JSON.stringify([s.topic,s.g,m.after,m.schema,m.fetch])
    let group=reads.get(key)
    const cost=group?1024:65549
    if(queued+cost>limit)return reject(s,m.id,'overload')
    if(!group){
      group={peers:[],cost:0}
      reads.set(key,group)
      defer(()=>flushRead(key,group,s.topic,m.after,m.schema,s.g,m.fetch))
    }else counters.sharedPulls++
    s.busy=window
    queued+=cost
    group.cost+=cost
    group.peers.push({s,id:m.id})
    if(group.peers.length===64)reads.delete(key)
  }
  async function flushRead(key,group,topic,after,schema,g,fetch){
    if(reads.get(key)===group)reads.delete(key)
    try{
      let frame,state
      try{
        counters.storeReads++
        const cursor=BigInt(after),page=await store.pull(topic,cursor,catchupBytes+16)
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
        // A client that can fetch gets the state over HTTP, which waits for a slow link and has no size limit.
        // Far behind in edits, or in bytes: at least four more pages of large edits.
        if(fetch&&snapshots&&(page.head-cursor>snapshots.behind||BigInt(deltas.length)*4n<page.head-cursor)&&snapshots.schema(topic)===schema){
          frame={op:'page',after,next:after,head:String(page.head),deltas:[],fetch:true}
        }else if(snapshots&&schema&&page.head-cursor>snapshots.behind){
          const snapshot=await snapshots.read(topic,schema,g,page.head).catch(()=>{snapshots.counters.snapshotErrors++})
          if(snapshot&&snapshot.seq>cursor+BigInt(deltas.length)){
            state=snapshot.text
            frame={op:'page',after,next:String(snapshot.seq),head:String(page.head>snapshot.seq?page.head:snapshot.seq),deltas:[]}
          }
        }
      }catch(e){
        counters.storageErrors++
        for(const {s,id} of group.peers)if(authorized(s))reject(s,id,e.message==='cursor ahead'?'resync':'unavailable')
        return
      }
      const body=JSON.stringify(envelope(group.peers[0].s,frame)).slice(1,-1)+(state===undefined?'}':`,"state":${state}}`)
      for(const {s,id} of group.peers){
        if(!authorized(s))continue
        // There is nothing to apply in a reply that only says where the state is.
        if(!frame.fetch){s.page=frame.next;s.pageAt=wall()}
        counters.pulled++
        try{send(s,Buffer.from(`{"id":${JSON.stringify(id)},${body}`))}catch{s.ws.terminate()}
      }
    }finally{
      for(const {s} of group.peers)s.busy=0
      queued-=group.cost
    }
  }
  // Do not retain the HTTP upgrade scope for the lifetime of a peer.
  function pong(){this.session.alive=true}
  function broken(){this.terminate()}
  function drop(){
    const s=this.session,peers=topics.get(s.topic)
    buckets[s.ordinal%buckets.length].delete(this)
    if(peers.delete(s))peers.early?.delete(s)
    if(!peers.size)topics.delete(s.topic)
    leave(s)
  }
  function message(buf,isBinary){
    try{
      if(isBinary)throw Error('expected text')
      handle(this.session,JSON.parse(buf)).catch(()=>this.close(1008,'invalid request'))
    }catch{this.close(1008,'invalid frame')}
  }
  server.on('upgrade',(req,socket,head)=>{
    socket.releaseDeadline?.()
    socket.on('error',()=>socket.destroy())
    const hash=auth(req),actor=acl.get(hash),room=req.url.match(/^\/v1\/([A-Za-z0-9_-]{1,64})$/)?.[1]
    if(draining||wss.clients.size>=capacity||!actor||actor.expires<=wall()||!actor.rooms.has(room)||(store.serving??store.healthy)===false){
      counters.denied++;socket.end('HTTP/1.1 403 Forbidden\r\nConnection: close\r\n\r\n');return
    }
    const topic=scoped(actor.tenant,room),route=store.route(topic),g=store.generations[route]
    if(store.available?.(route)===false){socket.end('HTTP/1.1 503 Service Unavailable\r\nConnection: close\r\n\r\n');return}
    wss.handleUpgrade(req,socket,head,ws=>{
      const s={ws,stream:socket,hash,actor,room,topic,route,g,ordinal:counters.opened+1,alive:true,busy:0,tokens:60,last:wall(),source:randomUUID()}
      ws.session=s
      const bucket=buckets[s.ordinal%buckets.length]
      bucket.add(ws)
      if(!topics.has(topic))topics.set(topic,new Set())
      topics.get(topic).add(s);counters.opened++
      ws.on('pong',pong)
      ws.on('error',broken)
      ws.on('close',drop)
      ws.on('message',message)
      enter(s);hello(s)
    })
  })
  function stale(s){return !authorized(s)||(s.page&&wall()-s.pageAt>30000)}
  function attach(hash,room,{reply,close,raw}){
    const actor=acl.get(hash)
    if(draining||links.size>=capacity||!actor||actor.expires<=wall()||!actor.rooms.has(room))return null
    const topic=scoped(actor.tenant,room),route=store.route(topic)
    if(!relayed(topic))throw Error('the edge does not deliver this topic')
    const ws=new Link(reply,close,links,raw)
    const s={ws,stream:null,hash,actor,room,topic,route,g:store.generations[route],alive:true,busy:0,tokens:60,last:wall(),source:''}
    ws.session=s;links.add(s);counters.opened++
    ws.gone=leave;enter(s)
    hello(s,{live:false})
    return ws
  }
  function receive(link,text){
    if(link.readyState!==WebSocket.OPEN)return
    try{
      const m=JSON.parse(text)
      if(m?.op==='live')throw Error('live messages go to the edge')
      handle(link.session,m).catch(()=>link.terminate())
    }catch{link.terminate()}
  }
  const beat=every(()=>{
    if(!slot)for(const s of links)if(stale(s))s.ws.terminate()
    // Distribute keepalives so one tick does not schedule 10,000 TLS writes.
    const bucket=buckets[slot]
    slot=(slot+1)%buckets.length
    for(const ws of bucket){
      const s=ws.session
      if(stale(s)||!s.alive){ws.terminate();continue}
      s.alive=false;ws.ping()
    }
  },100)
  return {
    server:listener,stats,attach,receive,whole,
    // Show values to everyone in a room now. They are not stored.
    stage(tenant,room,values){
      const topic=scoped(tenant,room)
      stageOf(topic,room,store.generations[store.route(topic)]).set(values)
    },
    people(tenant,room){return stages.get(scoped(tenant,room))?.people()??{connections:0,users:0,joined:0,left:0}},
    async listen(port=0,host='127.0.0.1'){listener.listen(port,host);await once(listener,'listening');return listener.address().port},
    // Add or remove one credential without going through all of them.
    grant(entry){
      const [[hash,actor]]=policy([entry])
      if(acl.has(hash))throw Error('bad access policy')
      acl.set(hash,actor);access(hash,actor)
    },
    revoke(hash){
      if(!acl.delete(hash))return
      access(hash,null)
      for(const ws of wss.clients)if(ws.session?.hash===hash){counters.revoked++;ws.terminate()}
      for(const s of links)if(s.hash===hash){counters.revoked++;s.ws.terminate()}
    },
    reload(entries){
      const next=policy(entries)
      for(const [hash,a] of next){
        const b=acl.get(hash)
        if(b&&a.user===b.user&&a.device===b.device&&a.tenant===b.tenant&&a.expires===b.expires&&a.write===b.write&&
          a.rooms.size===b.rooms.size&&[...a.rooms].every(r=>b.rooms.has(r)))next.set(hash,b)
      }
      const before=acl
      acl=next
      for(const [hash,a] of before)if(next.get(hash)!==a)access(hash,next.get(hash)??null)
      for(const [hash,a] of next)if(!before.has(hash))access(hash,a)
      for(const ws of wss.clients)if(!authorized(ws.session)){counters.revoked++;ws.terminate()}
      for(const s of links)if(!authorized(s)){counters.revoked++;s.ws.terminate()}
    },
    async stop(){
      draining=true;cancel(beat)
      for(const stage of stages.values())stage.stop()
      gate.stop()
      const until=Date.now()+5000
      while((queued||output||noticeBytes)&&Date.now()<until)await new Promise(r=>setTimeout(r,10))
      for(const ws of wss.clients)ws.terminate()
      for(const s of links)s.ws.terminate()
      gate.destroy();wss.close()
    }
  }
}
