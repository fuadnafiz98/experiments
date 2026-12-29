import {execFileSync,spawn} from 'node:child_process'
import {mkdtempSync,writeFileSync,readFileSync,rmSync} from 'node:fs'
import {join} from 'node:path'
import {tmpdir} from 'node:os'
import {once} from 'node:events'
import {strict as assert} from 'node:assert'

const tmp=mkdtempSync(join(tmpdir(),'canary-'))
const dir=join(tmp,'data'),key=join(tmp,'key'),crt=join(tmp,'cert'),users=join(tmp,'users'),config=join(dir,'server.json')
let server
try{
  execFileSync('openssl',['req','-x509','-newkey','ec','-pkeyopt','ec_paramgen_curve:prime256v1','-nodes',
    '-days','1','-subj','/CN=localhost','-addext','subjectAltName=IP:127.0.0.1','-keyout',key,'-out',crt],{stdio:'ignore'})
  writeFileSync(users,JSON.stringify(Array.from({length:100},(_,i)=>({tenant:'load',user:'u'+i,device:'a',rooms:['r'+Math.floor(i/10)],write:true,expires:Date.now()+60000}))))
  execFileSync(process.execPath,['provision.mjs',dir,crt,key,users,'2'])
  const settings=JSON.parse(readFileSync(config));settings.port=0
  writeFileSync(config,JSON.stringify(settings))
  server=spawn(process.execPath,['server.mjs',config],{stdio:['ignore','pipe','inherit']})
  const [line]=await once(server.stdout,'data')
  const port=JSON.parse(line).port
  const path=join(tmp,'remote.json')
  writeFileSync(path,JSON.stringify({synthetic:true,url:'wss://127.0.0.1:'+port,certFile:crt,
    metricsFile:settings.metricsFile,enrollment:join(dir,'enrollment.json')}))
  const output=execFileSync(process.execPath,['soak.mjs'],{encoding:'utf8',timeout:30000,
    env:{...process.env,CANARY_CONFIG:path,USERS:100,ROOMS:10,SECONDS_TO_RUN:3}})
  assert.equal(JSON.parse(output.trim().split('\n').at(-1)).passed,true)
  console.log('PASS remote driver protocol over loopback, dedicated credentials and metrics')
}finally{
  if(server?.exitCode===null){server.kill();await once(server,'exit')}
  rmSync(tmp,{recursive:true})
}
