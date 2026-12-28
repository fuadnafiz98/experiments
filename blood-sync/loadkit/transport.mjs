import http from 'node:http'
import https from 'node:https'
import {createSecureContext} from 'node:tls'
import {readFileSync} from 'node:fs'
import {setTimeout as sleep} from 'node:timers/promises'
import {WebSocket} from 'ws'
import {check} from './engine.mjs'

const max=1048576
function httpCall(url,agent,options,body,signal){
  const api=url.protocol==='https:'?https:http
  return new Promise((resolve,reject)=>{
    const req=api.request(url,{...options,signal,agent},r=>{
      const chunks=[]
      let size=0
      r.on('data',b=>{
        if((size+=b.length)>max){r.destroy(Error('response too large'));return}
        chunks.push(b)
      })
      r.once('error',reject)
      r.once('end',()=>resolve({status:r.statusCode,body:Buffer.concat(chunks)}))
    })
    req.once('error',reject)
    req.end(body)
  })
}
function pathURL(origin,path){
  const url=new URL(path,origin)
  check(url.origin===origin&&!url.username&&!url.password,'path must stay on target')
  return url
}
export async function connect(p,shard,run){
  const url=new URL(process.env.LOAD_ORIGIN||p.origin)
  check(url.href===url.origin+'/'&&['https:','http:'].includes(url.protocol),'set an HTTP(S) origin without path or credentials')
  let permitUntil=Infinity
  const target=url.origin,secure=url.protocol==='https:'
  const ca=process.env.LOAD_CA?readFileSync(process.env.LOAD_CA):undefined
  if(!['127.0.0.1','[::1]'].includes(url.hostname)){
    check(secure,'remote tests require TLS')
    const res=await httpCall(new URL('/.well-known/loadkit',url),false,{ca},null,AbortSignal.timeout(5000))
    check(res.status===200,'target did not opt in')
    const permit=JSON.parse(res.body)
    permitUntil=permit.until
    check(permit.plan===p.hash&&permit.run===run&&Number.isSafeInteger(permit.until)&&
      permit.until>Date.now()+p.duration,'missing or expired load-test permit')
  }
  const metrics={target,opened:0,closed:0,unexpected:0,sent:0,received:0}
  const api=secure?https:http
  const agent=new api.Agent({keepAlive:true,maxSockets:p.parallel,ca})
  const secureContext=secure?createSecureContext({ca}):undefined
  const mod=await import(p.adapter)
  const app=await mod.create({p,shard,run})
  const sockets=[],pending=new Map()
  let closing=false
  const close=()=>{
    closing=true
    for(const s of sockets)if(s)s.ws.terminate()
    agent.destroy()
  }
  const channel=first=>Math.floor((first-shard.first)/p.batch)%shard.channels
  async function open(i){
    const c={index:i,first:shard.first+i*p.batch}
    const {path,headers,initial}=app.open(c)
    const endpoint=pathURL(target,path)
    endpoint.protocol=secure?'wss:':'ws:'
    const ws=c.ws=new WebSocket(endpoint,{headers,secureContext,handshakeTimeout:p.timeoutMs,
      perMessageDeflate:false,maxPayload:max,followRedirects:false})
    sockets[i]=c
    await new Promise((resolve,reject)=>{
      const timer=setTimeout(()=>{ws.terminate();reject(Error('setup timeout'))},p.timeoutMs)
      const ready=()=>{clearTimeout(timer);metrics.opened++;c.ready=true;resolve()}
      ws.on('error',()=>ws.terminate())
      ws.on('close',()=>{
        clearTimeout(timer)
        if(!closing)metrics.closed++
        for(const entry of pending.values())if(entry.c===c)entry.fail()
        reject(Error('socket closed during setup'))
      })
      ws.on('open',()=>{
        if(initial)ws.send(initial)
        if(!app.handshake)ready()
      })
      ws.on('message',(buf,binary)=>{
        metrics.received+=buf.length
        try{
          if(!c.ready){
            if(!app.handshake(c,buf,binary))throw Error('handshake mismatch')
            ready();return
          }
          const msg=app.parse(c,buf,binary)
          if(msg===null)return
          const entry=pending.get(msg.id)
          if(!entry||entry.c!==c){metrics.unexpected++;return}
          entry.done(msg)
        }catch{metrics.unexpected++;ws.terminate()}
      })
    })
  }
  try{
    const begin=performance.now()
    let next=0
    await Promise.all(Array.from({length:Math.min(32,shard.channels)},async()=>{
      while(!closing&&next<shard.channels){
        const index=next++
        const wait=begin+1000*index/p.connectPerSecond-performance.now()
        if(wait>0)await sleep(wait)
        if(!closing)await open(index)
      }
    }))
    check(!metrics.closed,'socket lost before start')
  }catch(e){close();throw e}
  async function request(ctx,signal){
    const c=shard.channels?sockets[channel(ctx.first)]:null
    const {body,path,method='POST',headers}=app.encode(ctx,c)
    const n=Buffer.byteLength(body??'')
    check(n<=max,'request too large')
    if(!c){
      metrics.sent+=n
      const msg=await httpCall(pathURL(target,path),agent,{method,headers},body,signal)
      metrics.received+=msg.body.length
      return app.verify(ctx,msg)
    }
    check(c.ws.readyState===WebSocket.OPEN&&c.ws.bufferedAmount+n<=max,'socket busy')
    return new Promise((resolve,reject)=>{
      function clear(){pending.delete(ctx.id);signal.removeEventListener('abort',fail)}
      function fail(){clear();reject(Error('transport'))}
      function done(msg){
        clear()
        try{resolve(app.verify(ctx,msg))}catch{resolve(false)}
      }
      pending.set(ctx.id,{c,done,fail})
      signal.addEventListener('abort',fail,{once:true})
      metrics.sent+=n
      try{c.ws.send(body,err=>{if(err)fail()})}catch{fail()}
    })
  }
  return {request,close,permitUntil,metrics:()=>({...metrics})}
}
