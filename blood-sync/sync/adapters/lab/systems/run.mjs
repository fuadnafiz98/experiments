import {spawn,execFileSync,execFile} from 'node:child_process'
import {createInterface} from 'node:readline'
import {cpSync,mkdirSync,mkdtempSync,readFileSync,rmSync,existsSync,writeFileSync} from 'node:fs'
import {connect} from 'node:net'
import {promisify} from 'node:util'

const run=promisify(execFile),here=new URL('.',import.meta.url).pathname
const [name,people='100',per='10',rate='50',seconds='8']=process.argv.slice(2)
const cache=process.env.HOME+'/.cache/blood-async/systems',home=cache+'/'+name
mkdirSync(home,{recursive:true})
for(const file of ['clients.mjs','servers/'+name+'.mjs'])cpSync(here+file,home+'/'+file.split('/').pop())
if(existsSync(here+'servers/'+name))cpSync(here+'servers/'+name,home+'/'+name,{recursive:true})
const source=readFileSync(home+'/'+name+'.mjs','utf8'),packages=JSON.parse(source.match(/^export const packages=(\[.*\])$/m)?.[1].replaceAll("'",'"')??'[]')
if(!existsSync(home+'/ready')||readFileSync(home+'/ready','utf8')!==packages.join()){
  writeFileSync(home+'/package.json','{"private":true,"type":"module"}')
  if(packages.length)execFileSync('npm',['install','--no-audit','--no-fund','--loglevel=error',...packages],{cwd:home,stdio:['ignore',2,2]})
  writeFileSync(home+'/ready',packages.join())
}
const system=await import(home+'/'+name+'.mjs'),dir=mkdtempSync(cache+'/room-'),groups=[],undo=[],tag='blood-lab-'+process.pid
const pause=ms=>new Promise(r=>setTimeout(r,ms))
let over=false
const context={dir,home,people:+people,per:+per,rooms:people/per,pause,
  freePort(){return 20000+Math.floor(Math.random()*9000)},
  async spawn(command,args,env={}){
    const unit=tag+'-'+groups.length
    const child=spawn('systemd-run',['--user','--scope','-q','--unit',unit,'-p','MemorySwapMax=0','taskset','-c','2,3',command==='node'?process.execPath:command,...args],{cwd:home,stdio:['pipe','pipe','pipe'],env:{...process.env,TMPDIR:dir,...env}})
    let log='';const keep=d=>{log=(log+d).slice(-20000)};child.stderr.on('data',keep)
    child.lines=[];createInterface({input:child.stdout}).on('line',l=>{child.lines.push(l);keep(l+'\n')})
    child.log=()=>log
    child.on('exit',code=>{if(!over)fail(command+' stopped with '+code+'\n'+log.slice(-3000))})
    await pause(300);groups.push('/sys/fs/cgroup'+readFileSync('/proc/'+child.pid+'/cgroup','utf8').trim().slice(3))
    undo.push(()=>run('systemctl',['--user','stop',unit+'.scope']).catch(()=>{}))
    return child
  },
  async docker(image,{args=[],command=[],ports={},env={},label='box'}={}){
    const box=tag+'-'+label
    undo.push(()=>run('docker',['rm','-fv',box]).catch(()=>{}))
    const {stdout}=await run('docker',['run','-d','--name',box,'--cpuset-cpus','2,3',...Object.entries(ports).flatMap(([out,inside])=>['-p',`127.0.0.1:${out}:${inside}`]),...Object.entries(env).flatMap(([k,v])=>['-e',k+'='+v]),...args,image,...command])
    const {stdout:pid}=await run('docker',['inspect','-f','{{.State.Pid}}',box])
    if(+pid)groups.push('/sys/fs/cgroup'+readFileSync('/proc/'+pid.trim()+'/cgroup','utf8').trim().slice(3))
    return {name:box,id:stdout.trim(),exec:(...c)=>run('docker',['exec',box,...c]),log:async()=>{const l=await run('docker',['logs','--tail','60',box]);return l.stdout+l.stderr}}
  },
  async network(){await run('docker',['network','create',tag]);undo.unshift(()=>run('docker',['network','rm',tag]).catch(()=>{}));return tag},
  async listening(port,limit=60000){
    for(const until=Date.now()+limit;;){
      if(await new Promise(ok=>{const s=connect(port,'127.0.0.1',()=>{s.destroy();ok(true)});s.on('error',()=>ok(false))}))return
      if(Date.now()>until)throw Error('nothing listens on '+port)
      await pause(100)
    }
  },
  async answers(url,options={},limit=90000){
    for(const until=Date.now()+limit;;){
      try{const r=await fetch(url,options);if(r.ok)return r}catch{}
      if(Date.now()>until)throw Error('no answer from '+url)
      await pause(250)
    }
  }}
async function end(code){
  over=true;workers.forEach(w=>w.kill('SIGKILL'))
  for(const f of undo.reverse())await f()
  try{rmSync(dir,{recursive:true,force:true})}catch{}
  process.exit(code)
}
const label=process.env.LABEL??name,warm=Number(process.env.WARM??0)
const record=row=>{if(process.env.OUT)execFileSync('tee',['-a',process.env.OUT],{input:JSON.stringify({at:new Date().toISOString(),...row})+'\n',stdio:['pipe','ignore','inherit']})}
let failing=false
async function fail(why){if(failing||over)return;failing=true;console.log(name.padEnd(12),'FAILED',String(why).slice(0,3000));record({name:label,failed:true,why:String(why).slice(0,300)});await end(1)}
const workers=[]
process.on('SIGTERM',()=>fail('stopped'));process.on('SIGINT',()=>fail('stopped'))
process.on('unhandledRejection',e=>fail(e?.stack??e))
setTimeout(()=>fail('gave up after '+(process.env.LIMIT??150)+' s'),(process.env.LIMIT??150)*1000)
const table=text=>Object.fromEntries(text.trim().split('\n').map(l=>l.split(' ')))
const cpu=()=>groups.reduce((n,g)=>n+ +table(readFileSync(g+'/cpu.stat','utf8')).usage_usec,0)
const memory=()=>groups.reduce((n,g)=>{const m=table(readFileSync(g+'/memory.stat','utf8'));return n+(+m.anon+ +m.shmem)/1048576},0)
const ownUser=()=>groups.reduce((n,g)=>n+ +table(readFileSync(g+'/cpu.stat','utf8')).user_usec/1000,0)+workers.reduce((n,w)=>n+readFileSync('/proc/'+w.pid+'/stat','utf8').split(') ')[1].split(' ')[11]*10,0)
const load=()=>{const v=readFileSync('/proc/stat','utf8').split('\n')[0].split(/\s+/);return (+v[1]+ +v[2])*10-ownUser()}
try{
  const info=await system.start(context),count=Math.max(4,Math.ceil(people/(system.perProcess??25))),answers=[]
  writeFileSync(dir+'/info.json',JSON.stringify(info??{}))
  for(let i=0;i<count;i++){
    const w=spawn('taskset',['-c',process.env.CLIENTS??'4-11',process.execPath,'--max-old-space-size=3000',home+'/clients.mjs',name,dir+'/info.json',i,count,people,per,rate,seconds],{cwd:home,stdio:['pipe','pipe','pipe']})
    let log='';w.stderr.on('data',d=>{log=(log+d).slice(-6000);if(process.env.LOUD)process.stderr.write(d)})
    w.next=(it=>async()=>{for(;;){const v=await it.next();if(v.done)return fail('client stopped\n'+log.slice(-3000));if(v.value.startsWith('@@'))return JSON.parse(v.value.slice(2))}})(createInterface({input:w.stdout})[Symbol.asyncIterator]())
    workers.push(w)
  }
  await Promise.all(workers.map(w=>w.next()));await pause(3000)
  const idle=memory();let peak=idle
  const watch=setInterval(()=>{try{peak=Math.max(peak,memory())}catch{}},250)
  workers.forEach(w=>w.stdin.write('go\n'));await pause(warm*1000)
  const c0=cpu(),s0=load(),t0=Date.now();await pause((seconds-warm)*1000)
  const used=(cpu()-c0)/1000/(Date.now()-t0),strangers=(load()-s0)/(Date.now()-t0)
  answers.push(...await Promise.all(workers.map(w=>w.next())));clearInterval(watch)
  const late=answers.flatMap(a=>a.late).sort((a,b)=>a-b),sent=answers.reduce((n,a)=>n+a.sent,0),failed=answers.reduce((n,a)=>n+a.failed,0),q=p=>late.length?late[Math.min(late.length-1,Math.floor(late.length*p))]/1000:null
  const saved=answers.flatMap(a=>a.saved).sort((a,b)=>a-b),mark=p=>saved.length?saved[Math.floor((saved.length-1)*p)]/1000:null
  const r={name:label,warm,seconds:+seconds,samples:late.length,saved50:mark(.5),saved95:mark(.95),people:+people,per:+per,rate:+rate,sent,failed,expected:(sent-failed)*(per-1),got:answers.reduce((n,a)=>n+a.got,0),p50:q(.5),p95:q(.95),p99:q(.99),max:q(1),cores:used,busiestClient:Math.max(...answers.map(a=>a.busy)),idle,peak,strangers}
  console.log(label.padEnd(22),`${sent} edits | p50 ${r.p50?.toFixed(1)} p95 ${r.p95?.toFixed(1)} p99 ${r.p99?.toFixed(1)} max ${r.max?.toFixed(1)} ms${r.saved50?` | saved ${r.saved50.toFixed(1)} / ${r.saved95.toFixed(1)}`:''} | cpu ${(used*100).toFixed(0)}% | busiest client ${(r.busiestClient*100).toFixed(0)}% | idle ${idle.toFixed(0)} peak ${peak.toFixed(0)} MiB | ${r.got===r.expected?'all delivered':`DELIVERED ${r.got} of ${r.expected}`}${failed?` | ${failed} edits refused: ${answers.map(a=>a.why).find(Boolean)}`:''}${strangers>.5?` | disturbed ${strangers.toFixed(1)}`:''}`)
  record({...r,...strangers>.5&&{discarded:true}})
  await end(strangers>.5?3:0)
}catch(e){await fail(e?.stack??e)}
