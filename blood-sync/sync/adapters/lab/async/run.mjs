import {spawn} from 'node:child_process'
import {createInterface} from 'node:readline'
import {readFileSync} from 'node:fs'
const [name,conns='10000',rate='50000',seconds='5',bytes='256',delay='0']=process.argv.slice(2)
const bin=process.env.BIN??process.env.HOME+'/.cache/blood-async/bin'
const how={go:['go'],'go-small':['go','64'],'go-epoll':['go-epoll'],'rust-tasks':['rust-tasks'],'rust-tuned':['rust-tuned'],
  'rust-ring':['rust-ring'],'blood-tasks':['blood-tasks'],'blood-ring':['blood-ring']}[name]
if(!how)throw Error('unknown server '+name)
const port=String(20000+Math.floor(Math.random()*9000)),cmd=[bin+'/'+how[0],port,...how.slice(1)]
const unit='duel-'+process.pid
const server=spawn('systemd-run',['--user','--scope','-q','--unit',unit,'-p','MemorySwapMax=0','taskset','-c','2',...cmd],{stdio:['ignore','inherit','inherit']})
await new Promise(r=>setTimeout(r,400))
const group='/sys/fs/cgroup'+readFileSync('/proc/'+server.pid+'/cgroup','utf8').trim().slice(3)
const stat=()=>{const o=Object.fromEntries(readFileSync(group+'/cpu.stat','utf8').trim().split('\n').map(l=>l.split(' ')));return Number(o.usage_usec)}
const core=()=>{const v=readFileSync('/proc/stat','utf8').split('\n').find(l=>l.startsWith('cpu2 ')).split(/\s+/).slice(1).map(Number);return 10*(v[0]+v[1]+v[2]+v[5]+v[6])}
const mem=()=>readFileSync(group+'/memory.current')/1048576,rss=()=>+readFileSync('/proc/'+server.pid+'/status','utf8').match(/VmRSS:\s+(\d+)/)[1]/1024
const load=spawn('taskset',['-c','4-11',bin+'/load','127.0.0.1',port,conns,bytes,rate,seconds,'4',delay],{stdio:['pipe','pipe','inherit']})
const it=createInterface({input:load.stdout})[Symbol.asyncIterator]();const first=(await it.next()).value
if(first!=='ready'){server.kill();throw Error('load failed')}
await new Promise(r=>setTimeout(r,800))
const others=()=>{const all=readFileSync('/proc/stat','utf8').split('\n').filter(l=>/^cpu\d+ /.test(l)&&!l.startsWith('cpu2 ')).reduce((n,l)=>{const v=l.split(/\s+/);return n+ +v[1]+ +v[2]},0);const t=readFileSync('/proc/'+load.pid+'/stat','utf8').split(') ')[1].split(' ');return 10*(all-t[11])}
const idle={rss:rss(),mem:mem()},c0=core(),u0=stat(),o0=others(),t0=Date.now();load.stdin.write('go\n')
let strangers=0
let peak=0;const w=setInterval(()=>{peak=Math.max(peak,rss());try{strangers=(others()-o0)/(Date.now()-t0)}catch{}},100)
const line=(await it.next()).value;clearInterval(w);if(!line){server.kill();throw Error(name+' load failed')}
const r=JSON.parse(line),c=core()-c0,u=(stat()-u0)/1000;server.kill('SIGKILL')
if(process.env.STRICT&&strangers>.5){console.error(JSON.stringify({name,discarded:true,strangers}));process.exit(3)}
const f=n=>n.toFixed(1)
console.log([name.padEnd(12),'msg/s',String(r.perSecond).padStart(7),'| cpu us/msg',f(c*1000/r.sent).padStart(5),'(own',f(u*1000/r.sent)+')','| p50',r.p50us,'p99',r.p99us,'p99.9',r.p999us,'us | idle RSS',f(idle.rss),'MiB, with kernel',f(idle.mem),'| peak RSS',f(peak),r.bad?'BAD '+r.bad:''].join(' '))
console.error(JSON.stringify({at:new Date().toISOString(),seconds:+seconds,name,conns:+conns,rate:+rate,bytes:+bytes,delay:+delay,...r,coreMs:c,ownMs:u,idleRss:idle.rss,idleCgroup:idle.mem,peakRss:peak,strangers}))
process.exit(0)
