// Run from a checkout alongside sync/ with built Blood workers.
import {fixture,credential} from '../sync/adapters/service/fixture.mjs'
import {plan,check} from './engine.mjs'
import {spawn} from 'node:child_process'
import {once} from 'node:events'
import {writeFileSync} from 'node:fs'
import {join} from 'node:path'
import {fileURLToPath} from 'node:url'

const [file,out,run]=process.argv.slice(2)
const p=plan(file)
check(p.workers===1&&p.users<=10000&&/^[a-zA-Z0-9_-]+$/.test(run),'one local generator only')
const users=Array.from({length:p.users},(_,i)=>credential('u'+i,['r'+Math.floor(i/p.roomSize)],'load'))
const f=await fixture(users)
let peak=0
const timer=setInterval(()=>peak=Math.max(peak,process.memoryUsage().rss),100)
try{
  const path=join(f.dir,'tokens')
  writeFileSync(path,JSON.stringify(users.map(({entry,token})=>({user:entry.user,token}))),{mode:0o600})
  const cp=spawn(process.execPath,[fileURLToPath(new URL('cli.mjs',import.meta.url)),'local',file,out,run],
    {stdio:'inherit',env:{...process.env,LOAD_ORIGIN:f.url.replace('wss:','https:'),LOAD_CA:join(f.dir,'cert'),LOAD_USERS:path}})
  const [code]=await once(cp,'close')
  const s={...f.app.stats(),peak,cpu:process.cpuUsage()}
  writeFileSync(join(out,run+'-app.json'),JSON.stringify(s,null,2)+'\n',{flag:'wx'})
  check(code===0&&s.committed===p.users*p.phases.reduce((v,a)=>v+a.rounds,0),'receipt count mismatch')
}finally{clearInterval(timer);await f.close()}
