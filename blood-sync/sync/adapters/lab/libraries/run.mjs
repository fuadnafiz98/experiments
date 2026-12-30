import {spawn,execFileSync} from 'node:child_process'
import {createInterface} from 'node:readline'
import {connect} from 'node:net'
import {createHash,randomBytes} from 'node:crypto'
import {readFileSync,mkdtempSync,rmSync,writeFileSync} from 'node:fs'
const reachable=port=>new Promise((ok,no)=>{const s=connect(+port,'127.0.0.1',()=>{s.destroy();ok()});s.on('error',no)})
function admit(relay,people,per){
  let tokens=''
  for(let i=0;i<people;i++){
    const token=randomBytes(32).toString('base64url'),b=Buffer.alloc(42)
    b.writeUInt32LE(38);b[4]=71;b.writeUInt32LE(Math.floor(i/per),5);b[9]=1
    createHash('sha256').update(token).digest().copy(b,10);relay.write(b);tokens+=token
  }
  return tokens
}
const [name,conns='2000',rate='500',seconds='4',per='50',bytes='256']=process.argv.slice(2)
const lab=new URL('..',import.meta.url).pathname,cache=process.env.HOME+'/.cache/blood-async',bin=process.env.BIN??cache+'/libraries',npm=bin+'/npm/'
const port=String(20000+Math.floor(Math.random()*9000)),dir=mkdtempSync(cache+'/room-')
writeFileSync(dir+'/c.json',JSON.stringify({http_server:{port:+port,address:'127.0.0.1'},client:{insecure:true,allowed_origins:['*']},channel:{without_namespace:{history_size:300,history_ttl:'60s',force_recovery:true}},log:{level:'error'}}))
const ours=name.startsWith('blood')
const access=[]
if(name==='blood-nosave')for(let i=0;i<conns;i++){const token=randomBytes(32).toString('base64url');access.push(token);writeFileSync(dir+'/access',[createHash('sha256').update(token).digest('hex'),'one','u'+i,'phone','r'+Math.floor(i/per),Date.now()+86400000,'write'].join(' ')+'\n',{flag:'a'})}
const direct=[process.env.FANOUT??bin+'/fanout',dir+'/cert',dir+'/key','0','127.0.0.1']
const how={'blood-nosave':direct,'blood-live':direct,blood:['node',(process.env.LAB??lab)+'edge/heavy-serve.mjs',process.env.FANOUT??bin+'/fanout'],uwebsockets:['node',npm+'uws.mjs',port,...process.env.TLS?[dir]:[]],'socket.io':['node',npm+'socketio.mjs',port],hocuspocus:['node',npm+'hocus.mjs',port],
  'y-websocket':['node',bin+'/yjs/node_modules/y-websocket/bin/server.cjs'],'y-sweet':[bin+'/y-sweet/y-sweet','serve','--port',port,'--host','127.0.0.1',dir+'/y'],centrifugo:[bin+'/centrifugo/centrifugo','-c',dir+'/c.json']}[name]
if(!how)throw Error('unknown server '+name)
if(how[0]==='node')how[0]=process.execPath
const env={...process.env,PORT:port,HOST:'127.0.0.1',GOMAXPROCS:'1',TMPDIR:dir,MALLOC_ARENA_MAX:'2',NODE_ENV:'production'}
if(ours)Object.assign(env,{...process.env.TLS?{}:{BEHIND_PROXY:'1'},CROWD:`${conns/per}x${per}`,...access.length?{NO_SAVE:dir+'/access'}:{},LIVE_MS:process.env.LIVE_MS??(name==='blood'?'40':'0')})
execFileSync('openssl',['req','-x509','-newkey','ec','-pkeyopt','ec_paramgen_curve:prime256v1','-nodes','-days','3','-subj','/CN=localhost','-keyout',dir+'/key','-out',dir+'/cert'],{stdio:'ignore'})
const server=spawn('systemd-run',['--user','--scope','-q','-p','MemorySwapMax=0','taskset','-c','2',...how],{stdio:['pipe',ours?'pipe':'ignore','inherit'],env})
const die=m=>{console.log(name.padEnd(11),m);console.error(JSON.stringify({name:process.env.LABEL??name,failed:true,why:m}));try{execFileSync('systemctl',['--user','stop',unit()])}catch{}process.exit(1)}
const group=()=>'/sys/fs/cgroup'+readFileSync('/proc/'+server.pid+'/cgroup','utf8').trim().slice(3),unit=()=>group().split('/').pop()
let first='';server.stdout?.on('data',d=>{first+=d});server.on('exit',c=>{if(!over)die('server exited '+c)});let over=false
const limit=setTimeout(()=>die('gave up after 85 s'),85000)
let info=null
if(ours){while(!first.includes('\n'))await new Promise(r=>setTimeout(r,50));info=JSON.parse(first);if(access.length)info.tokens=access.join('');if(name==='blood-live')info.tokens=admit(server.stdin,conns,per)}
else for(let i=0;;i++){try{await reachable(port);break}catch{if(i>100)die('did not start');await new Promise(r=>setTimeout(r,100))}}
const p=info?.port??port
writeFileSync(dir+'/info',JSON.stringify(info))
execFileSync(process.execPath,[npm+'plan.mjs',name,dir+'/plan',String(p),conns,per,String(Math.max(3,Math.ceil(rate*seconds/conns*3))),bytes],{stdio:['ignore','inherit','inherit'],env:{...process.env,INFO:dir+'/info'}})
const load=spawn('taskset',['-c','4-11',bin+'/crowd',dir+'/plan',String(p),rate,seconds,'8'],{stdio:['pipe','pipe','inherit']})
const it=createInterface({input:load.stdout})[Symbol.asyncIterator]();if((await it.next()).value!=='ready')die('clients could not connect')
await new Promise(r=>setTimeout(r,2500))
const g=group(),mem=()=>{const s=Object.fromEntries(readFileSync(g+'/memory.stat','utf8').trim().split('\n').map(l=>l.split(' ')));return [s.anon/1048576,(+s.anon+ +s.kernel+ +s.sock)/1048576]}
const core=()=>{const v=readFileSync('/proc/stat','utf8').split('\n').find(l=>l.startsWith('cpu2 ')).split(/\s+/).slice(1).map(Number);return 10*(v[0]+v[1]+v[2]+v[5]+v[6])}
const others=()=>{const all=readFileSync('/proc/stat','utf8').split('\n').filter(l=>/^cpu\d+ /.test(l)&&!l.startsWith('cpu2 ')).reduce((n,l)=>{const v=l.split(/\s+/);return n+ +v[1]+ +v[2]},0);const t=readFileSync('/proc/'+load.pid+'/stat','utf8').split(') ')[1].split(' ');return 10*(all-t[11])}
const idle=mem(),c0=core(),o0=others(),t0=Date.now();let strangers=0;load.stdin.write('go\n');let peak=0;const w=setInterval(()=>{peak=Math.max(peak,mem()[0]);try{strangers=(others()-o0)/(Date.now()-t0)}catch{}},200)
await it.next();const c1=core();const line=(await it.next()).value;clearInterval(w);if(!line)die('load failed')
if(process.env.STRICT&&strangers>.5){over=true;console.error(JSON.stringify({name:process.env.LABEL??name,discarded:true,strangers}));try{execFileSync('systemctl',['--user','stop',unit()],{stdio:'ignore'})}catch{}rmSync(dir,{recursive:true,force:true});process.exit(3)}
const r=JSON.parse(line),busy=(c1-c0)/(+seconds)/10;over=true;clearTimeout(limit)
const out={at:new Date().toISOString(),name:process.env.LABEL??name,seconds:+seconds,warm:+(process.env.WARM??0),strangers,rate:+rate,...r,core:Math.round(busy),usPerDelivery:+((core()-c0)*1000/r.got).toFixed(1),idle:Math.round(idle[0]),idleKernel:Math.round(idle[1]),peak:Math.round(peak)}
console.log((process.env.LABEL??name).padEnd(20),`${conns} people, ${rate}/s | p50 ${r.p50} p95 ${r.p95} p99 ${r.p99} max ${r.max} ms | core ${out.core}% | ${out.usPerDelivery} us/delivery | idle ${out.idle} MiB (with kernel ${out.idleKernel}) peak ${out.peak} |`,r.got===r.expected?'all delivered':`DELIVERED ${r.got} of ${r.expected}`,r.closed?`closed ${r.closed}`:'')
console.error(JSON.stringify(out));try{execFileSync('systemctl',['--user','stop',unit()],{stdio:'ignore'})}catch{}rmSync(dir,{recursive:true,force:true});process.exit(0)
