// Disposable, memory-only reference application. Loopback only.
import http from 'node:http'
import {WebSocketServer} from 'ws'
import {check} from './engine.mjs'
export function reference(users,persist){
  check(Number.isSafeInteger(users)&&users>0&&users<=1000000,'fixture size')
  const owners=new Uint32Array(users),version=new Uint32Array(users),position=new Int32Array(users)
  const chat=new Map(),lines=new Array(users),cursor=new Uint16Array(users)
  let sessions=0,active=0,peakUsers=0,verified=0,connections=0,peakSockets=0,peakRss=0
  const sample=setInterval(()=>peakRss=Math.max(peakRss,process.memoryUsage().rss),100)
  function apply(name,u,value,round){
    switch(name){
      case 'chat':{
        const room=Math.floor(u/100)
        const log=chat.get(room)??[]
        if(!chat.has(room))chat.set(room,log)
        log.push(value)
        if(log.length>100)log.shift()
        return log.at(-1)
      }
      case 'document':
        if(round>0&&!lines[u]?.endsWith('-v'+round))throw Error('version')
        return lines[u]=value
      case 'game':
        check(value===-1||value===1,'illegal move')
        return position[u]+=value
      case 'cursor':return cursor[u]=value
      default:throw Error('action')
    }
  }
  const server=http.createServer((req,res)=>{
    if(req.url!=='/actions'||req.method!=='POST'){res.writeHead(404);res.end();return}
    let body=''
    req.on('data',b=>{body+=b;if(body.length>8192)req.destroy()})
    req.on('end',()=>{
      try{
        const {id,user,step}=JSON.parse(body)
        check(Number.isInteger(user)&&version[user]===step,'stale')
        verified++
        res.end(JSON.stringify({id,user,version:++version[user]}))
      }catch{res.writeHead(409);res.end()}
    })
  })
  const wss=new WebSocketServer({server,path:'/session',maxPayload:1048576,perMessageDeflate:false})
  wss.on('connection',ws=>{
    const owner=++sessions
    let range=null
    connections++;peakSockets=Math.max(peakSockets,connections)
    ws.on('error',()=>ws.terminate())
    ws.on('close',()=>{
      connections--
      if(range)each(range,u=>{if(owners[u]===owner){owners[u]=0;active--}})
    })
    function each({first,end,batch,channels,index},fn){
      for(let u=first+batch*index;u<end;u+=batch*channels)
        for(let v=u;v<Math.min(end,u+batch);v++)fn(v)
    }
    ws.on('message',raw=>{
      try{
        const m=JSON.parse(raw)
        if(!range){
          const {first,end,batch,channels,index}=m
          check([first,end,batch,channels,index].every(Number.isSafeInteger)&&first>=0&&first<end&&end<=users&&
            batch>=1&&batch<=512&&channels>=1&&channels<=users&&index>=0&&index<channels,'range')
          range=m
          each(m,u=>{check(!owners[u],'duplicate');owners[u]=owner;active++})
          peakUsers=Math.max(peakUsers,active)
          ws.send(JSON.stringify({ready:index}));return
        }
        const {first,id,count,step,name,round,values}=m
        check(values.length===count&&count>0&&count<=range.batch,'invalid size')
        const results=values.map((v,i)=>{
          const u=first+i
          check(owners[u]===owner&&version[u]===step,'stale or foreign action')
          const result=apply(name,u,v,round)
          version[u]++;verified++
          return result
        })
        const reply=()=>ws.send(JSON.stringify({first,id,step,results}))
        if(persist)persist(m).then(reply).catch(()=>ws.terminate())
        else reply()
      }catch{ws.terminate()}
    })
  })
  const metrics=()=>({peakUsers,peakSockets,verified,peakRss,roomCount:chat.size,
    minVersion:version.reduce((a,b)=>Math.min(a,b),Infinity),maxVersion:version.reduce((a,b)=>Math.max(a,b),0)})
  return {server,metrics,close(){clearInterval(sample);for(const ws of wss.clients)ws.terminate();wss.close();server.close();server.closeAllConnections()}}
}
