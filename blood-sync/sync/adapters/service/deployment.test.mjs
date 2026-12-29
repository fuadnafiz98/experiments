import {spawn,execFileSync} from 'node:child_process'
import {mkdtempSync,writeFileSync,readFileSync,rmSync} from 'node:fs'
import {join} from 'node:path'
import {tmpdir} from 'node:os'
import {once} from 'node:events'
import {strict as assert} from 'node:assert'
import https from 'node:https'
import {Session} from './client.mjs'
import {setTimeout as sleep} from 'node:timers/promises'

const tmp=mkdtempSync(join(tmpdir(),'release-'))
const dir=join(tmp,'data'),key=join(tmp,'key'),crt=join(tmp,'cert'),users=join(tmp,'users'),config=join(dir,'server.json')
let p,session,ca,port,token
const read=path=>JSON.parse(readFileSync(path))
async function launch(){
  p=spawn(process.execPath,['server.mjs',config],{stdio:['ignore','pipe','inherit']})
  const [line]=await once(p.stdout,'data')
  port=JSON.parse(line).port
  return Session.connect({url:'wss://127.0.0.1:'+port,token,ca,room:'chat'})
}
function get(path,secret){
  return new Promise((resolve,reject)=>{
    https.get({host:'127.0.0.1',port,ca,path,headers:{Authorization:'Bearer '+secret}},r=>{
      let text=''
      r.on('data',d=>text+=d)
      r.on('end',()=>resolve([r.statusCode,text]))
    }).on('error',reject)
  })
}
async function stop(){
  if(!p||p.exitCode!==null||p.signalCode!==null)return
  const exit=once(p,'exit')
  p.kill('SIGTERM');await exit
}
try{
  execFileSync('openssl',['req','-x509','-newkey','ec','-pkeyopt','ec_paramgen_curve:prime256v1','-nodes',
    '-days','1','-subj','/CN=localhost','-addext','subjectAltName=IP:127.0.0.1','-keyout',key,'-out',crt],{stdio:'ignore'})
  ca=readFileSync(crt)
  writeFileSync(users,JSON.stringify([{tenant:'x',user:'canary',device:'a',rooms:['chat'],write:true,expires:Date.now()+60000}]))
  execFileSync(process.execPath,['provision.mjs',dir,crt,key,users,'1'])
  token=read(join(dir,'enrollment.json'))[0].token
  const settings=read(config);settings.port=0
  writeFileSync(config,JSON.stringify(settings))
  session=await launch()
  const msg={op:'push',id:'test',data:'AA=='}
  assert.equal((await session.request(msg)).seq,'1')
  assert.equal((await get('/ready',''))[0],200)
  assert.equal((await get('/metrics',token))[0],404)
  const metrics=JSON.parse((await get('/metrics',readFileSync(settings.metricsFile,'utf8')))[1])
  assert.equal(metrics.committed,1)
  assert.ok(metrics.walBytes>0)
  const dead=once(p,'exit')
  const children=execFileSync('pgrep',['-P',String(p.pid)],{encoding:'utf8'}).trim().split('\n')
  assert.equal(children.length,1)
  process.kill(Number(children[0]),'SIGKILL')
  assert.equal((await dead)[0],1)
  session=await launch()
  assert.equal((await session.request(msg)).replayed,true)
  await stop()
  settings.minFreeBytes=Number.MAX_SAFE_INTEGER
  writeFileSync(config,JSON.stringify(settings))
  session=await launch()
  assert.equal((await get('/ready',''))[0],503)
  await assert.rejects(session.request({...msg,id:'blocked'}),/unavailable/)
  const page=await session.request({op:'pull',after:'0'})
  assert.deepEqual(page.deltas,['AA=='])
  await stop()
  delete settings.minFreeBytes
  writeFileSync(config,JSON.stringify(settings))
  session=await launch()
  assert.equal((await session.request({...msg,id:'blocked'})).seq,'2')
  const offline=once(session,'offline')
  writeFileSync(settings.policyFile,'[]')
  p.kill('SIGHUP')
  await offline
  await stop()
  console.log('PASS provisioning, TLS, metrics, worker death, fail-closed exit, restart, replay, disk reserve, policy reload')
}finally{
  session?.close()
  await stop()
  rmSync(tmp,{recursive:true})
}
