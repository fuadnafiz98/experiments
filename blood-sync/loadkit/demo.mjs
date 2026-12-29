import {reference} from './reference.mjs'
import {plan,check} from './engine.mjs'
import {spawn} from 'node:child_process'
import {once} from 'node:events'
import {writeFileSync} from 'node:fs'
import {join} from 'node:path'
import {fileURLToPath} from 'node:url'
const [file,out,run]=process.argv.slice(2)
const p=plan(file)
check(run&&/^[a-zA-Z0-9_-]{1,24}$/.test(run),'give the demo a run ID')
const app=reference(p.users)
try{
  app.server.listen(0,'127.0.0.1')
  await once(app.server,'listening')
  const child=spawn(process.execPath,[fileURLToPath(new URL('cli.mjs',import.meta.url)),'local',file,out,run],{
    stdio:'inherit',env:{...process.env,LOAD_ORIGIN:'http://127.0.0.1:'+app.server.address().port}})
  const [code]=await once(child,'close')
  const stats=app.metrics()
  console.log('Reference application',stats)
  writeFileSync(join(out,run+'-app.json'),JSON.stringify(stats,null,2)+'\n',{flag:'wx'})
  check(code===0&&stats.minVersion===stats.maxVersion&&stats.minVersion===p.phases.reduce((v,a)=>v+a.rounds,0)&&
    (p.mode==='http'||stats.peakUsers===p.users),'reference check failed')
}finally{app.close()}
