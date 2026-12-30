import {writeFileSync,chmodSync} from 'node:fs'
export const packages=['ws@8.18.3']
const user='Administrator',password='lab-password',admin={authorization:'Basic '+Buffer.from(user+':'+password).toString('base64')}
async function until(c,f){for(let i=0;;i++){try{return await f()}catch(e){if(i>60||/ 41[29] /.test(e.message))throw e;await c.pause(500)}}}
async function send(url,options){const r=await fetch(url,options);if(!r.ok)throw Error(url+' '+r.status+' '+await r.text());return r}
export async function start(c){
  const net=await c.network(),rest=c.freePort(),open=c.freePort(),manage=c.freePort(),base=`http://127.0.0.1:${rest}`
  const db=await c.docker('couchbase:community-8.0.2',{label:'db',args:['--network',net],ports:{[rest]:8091}})
  await c.answers(base+'/pools')
  const form=(path,values,headers={})=>send(base+path,{method:'POST',headers,body:new URLSearchParams(values)})
  await form('/pools/default',{memoryQuota:'1024',indexMemoryQuota:'256'})
  await form('/node/controller/setupServices',{services:'kv,n1ql,index'})
  await form('/settings/web',{username:user,password,port:'SAME'})
  await form('/settings/indexes',{storageMode:'forestdb'},admin)
  await form('/pools/default/buckets',{name:'lab',ramQuota:'512',bucketType:'couchbase'},admin)
  for(let i=0;;i++){
    const nodes=await fetch(base+'/pools/default/buckets/lab',{headers:admin}).then(r=>r.ok?r.json():{nodes:[]}).then(b=>b.nodes)
    if(nodes.length&&nodes.every(n=>n.status==='healthy'))break
    if(i>240)throw Error('bucket not ready');await c.pause(250)
  }
  const config=c.dir+'/sync-gateway.json'
  writeFileSync(config,JSON.stringify({bootstrap:{server:'couchbase://'+db.name,username:user,password,use_tls_server:false},api:{public_interface:':4984',admin_interface:':4985',metrics_interface:':4986'}}));chmodSync(config,0o644)
  const gateway=await c.docker('couchbase/sync-gateway:4.1.2-community',{label:'gateway',args:['--network',net,'-v',config+':/etc/sync_gateway/config.json:ro'],command:['/etc/sync_gateway/config.json'],ports:{[open]:4984,[manage]:4985}})
  const api=`http://127.0.0.1:${manage}`,json={...admin,'content-type':'application/json'}
  try{
    await c.answers(api+'/_ping',{headers:admin})
    await until(c,()=>send(api+'/lab/',{method:'PUT',headers:json,body:JSON.stringify({bucket:'lab',index:{num_replicas:0},sync:'function(doc){requireAccess(doc.room);channel(doc.room)}'})}))
    await c.answers(api+'/lab/',{headers:admin})
    for(let i=0;i<c.people;i++)await send(api+'/lab/_user/',{method:'POST',headers:json,body:JSON.stringify({name:'p'+i,password,admin_channels:['room'+Math.floor(i/c.per)]})})
  }catch(e){throw Error(e.message+'\n'+(await gateway.log()).slice(-2500))}
  return {port:open}
}
export async function open({port},room,me,seen){
  const {WebSocket}=await import('ws'),base=`http://127.0.0.1:${port}/lab`
  const session=await send(base+'/_session',{method:'POST',headers:{'content-type':'application/json'},body:JSON.stringify({name:me,password})})
  const cookie=session.headers.getSetCookie()[0].split(';')[0]
  await new Promise((ok,no)=>{
    const feed=new WebSocket(base.replace('http','ws')+'/_changes?feed=websocket',{headers:{cookie}})
    feed.on('error',no)
    feed.on('open',()=>feed.send(JSON.stringify({since:'0',include_docs:true,filter:'sync_gateway/bychannel',channels:room,heartbeat:30000})))
    feed.on('message',data=>{
      const changes=data.length?JSON.parse(data):null
      if(!changes||!changes.length)return ok()
      for(const change of changes)seen(change.doc?.text)
    })
  })
  return {edit:(id,text)=>send(base+'/'+id,{method:'PUT',headers:{'content-type':'application/json',cookie},body:JSON.stringify({room,text})})}
}
