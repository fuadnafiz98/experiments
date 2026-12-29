import {readFileSync,statSync,statfsSync} from 'node:fs'
import {join} from 'node:path'
import {monitorEventLoopDelay} from 'node:perf_hooks'
import {gateway} from './gateway.mjs'
import {Rooms} from '../rooms.mjs'
import {Replicated} from './pg.mjs'

process.umask(0o077)
const json=path=>JSON.parse(readFileSync(path,'utf8'))
const config=json(process.argv[2])
const {backend,policyFile,certFile,keyFile,metricsFile,port=8443,host='127.0.0.1'}=config
const metricsToken=readFileSync(metricsFile,'utf8').trim()
if(metricsToken.length<32)throw Error('metrics secret too short')
const loop=monitorEventLoopDelay({resolution:50})
loop.enable()
let store
const reserve=config.minFreeBytes??1073741824
if(!Number.isSafeInteger(reserve)||reserve<0)throw Error('invalid disk reserve')
let freeBytes=null
function sampleSpace(){
  if(backend!=='sqlite')return
  try{
    const fs=statfsSync(config.directory)
    freeBytes=fs.bavail*fs.bsize
  }catch{freeBytes=null}
}
function writable(){return backend!=='sqlite'||(freeBytes!==null&&freeBytes>reserve)}
if(backend==='sqlite'){
  store=await Rooms.open(config.directory)
  if(JSON.stringify(store.generations)!==JSON.stringify(config.generations)){
    await store.close()
    throw Error('unapproved generation')
  }
  if(config.superviseShards===true)store.supervise()
}else if(backend==='postgres'){
  const {host,port,user,database,caFile,passwordFile}=config.pg
  const local=host.startsWith('/')
  if(!local&&!caFile)throw Error('PG requires CA')
  const pg={host,port,user,database,ssl:local?false:{ca:readFileSync(caFile),rejectUnauthorized:true}}
  if(passwordFile)pg.password=readFileSync(passwordFile,'utf8').trim()
  store=await Replicated.open(pg,config.generation,config.term)
}else throw Error('unknown backend')
function telemetry(){
  const m={backend,loopP99Ms:loop.percentile(99)/1e6,cpu:process.cpuUsage()}
  if(backend==='sqlite'){
    m.workers=store.workers?.map((w,i)=>({...w,available:store.available(i)}))
    m.walBytes=0
    for(let i=0;i<store.shards.length;i++){
      try{m.walBytes+=statSync(join(config.directory,i+'.db-wal')).size}catch(e){if(e.code!=='ENOENT')m.walBytes=null}
    }
    m.freeBytes=freeBytes
    m.minFreeBytes=reserve
    m.writable=writable()
  }
  if(config.drillFile){
    try{m.restoreDrillAgeSeconds=(Date.now()-statSync(config.drillFile).mtimeMs)/1000}catch{m.restoreDrillAgeSeconds=null}
  }
  return m
}
sampleSpace()
const app=gateway({store,writable,catchupBytes:config.catchupBytes,key:readFileSync(keyFile),cert:readFileSync(certFile),entries:json(policyFile),
  metricsToken,telemetry,trace:config.trace?event=>console.log(JSON.stringify(event)):undefined})
await app.listen(port,host)
console.log(JSON.stringify({event:writable()?'ready':'read-only',backend,port:app.server.address().port}))
let stopping=false,probing=false
async function stop(code){
  if(stopping)return
  stopping=true
  clearInterval(health)
  setTimeout(()=>process.exit(1),20000).unref()
  await app.stop()
  await store.close()
  process.exit(code)
}
const health=setInterval(async()=>{
  if(probing||stopping)return
  probing=true
  try{
    sampleSpace()
    if(!store.supervisors&&!store.healthy)throw Error('offline')
    if(store.probe&&!store.pending)await store.probe()
  }catch{console.error('storage unhealthy, draining');await stop(1)}
  finally{probing=false}
},2000)
process.on('SIGHUP',()=>{
  try{app.reload(json(policyFile))}
  catch{app.reload([]);console.error('invalid policy, all grants withdrawn')}
})
for(const sig of ['SIGINT','SIGTERM'])process.on(sig,()=>stop(0))
