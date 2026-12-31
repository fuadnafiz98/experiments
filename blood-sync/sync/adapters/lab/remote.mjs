import {spawn,execFileSync} from 'node:child_process'
import {createInterface} from 'node:readline'
import {createHash,randomBytes} from 'node:crypto'
import {appendFileSync,readFileSync,mkdtempSync,rmSync,writeFileSync} from 'node:fs'
import {setTimeout as sleep} from 'node:timers/promises'
const [mode,people='100',rate='50',seconds='15',per='50',bytes='256']=process.argv.slice(2)
const {BOX,SOCKET,OUT,HOME,LOCAL,LATE}=process.env,ports=LOCAL?0:Number(process.env.PORTS??0),door=Number(process.env.DOOR??9101),REMOTE=LOCAL?'127.0.0.1':process.env.REMOTE,home='/opt/blood-sync',unit='blood-sync-test',cache=HOME+'/.cache/blood-async',bin=cache+'/libraries'
if(!BOX||!REMOTE||!['nosave','first','parallel'].includes(mode))throw Error('usage: BOX=user@host REMOTE=address node remote.mjs nosave|first|parallel people rate seconds')
const ssh=[...SOCKET?['-o','ControlPath='+SOCKET]:[],'-o','BatchMode=yes',BOX],box=text=>execFileSync('ssh',[...ssh,text],{encoding:'utf8',maxBuffer:1<<26})
const dir=mkdtempSync(cache+'/room-'),warm=Number(process.env.WARM??3)
const settings=['DynamicUser=yes','StateDirectory='+unit,'MemoryMax=750M','MemorySwapMax=0','LimitNOFILE=65536','NoNewPrivileges=yes','ProtectHome=yes'].flatMap(p=>['-p',p]).join(' ')
let command,tokens=''
if(mode==='nosave'){
  const list=Array.from({length:+people},()=>randomBytes(32).toString('base64url'));tokens=list.join('')
  writeFileSync(dir+'/access',list.map((t,i)=>[createHash('sha256').update(t).digest('hex'),'one','u'+i,'phone','r'+Math.floor(i/per),Date.now()+7200000,'write'].join(' ')).join('\n')+'\n')
  const upload=spawn('ssh',[...ssh,`cat > ${home}/access`],{stdio:['pipe','ignore','inherit']});upload.stdin.end(readFileSync(dir+'/access'));await new Promise(r=>upload.on('exit',r))
  box(`cd ${home} && chmod 644 access && [ -f cert ] || (cd ${home} && openssl req -x509 -newkey ec -pkeyopt ec_paramgen_curve:prime256v1 -nodes -days 3 -subj /CN=blood-sync-test -keyout key -out cert 2>/dev/null && chmod 644 key cert)`)
  command=`-E NO_SAVE=${home}/access ${home}/fanout ${home}/cert ${home}/key 0 ${LOCAL?'127.0.0.1':'0.0.0.0'}`
}else command=`-E HOST=${REMOTE} -E LIVE_MS=40 -E CROWD=${people/per}x${per} -E EARLY=${mode==='parallel'?1:0} /bin/sh -c 'TMPDIR=$STATE_DIRECTORY exec ${home}/node/bin/node ${home}/app/adapters/lab/edge/heavy-serve.mjs ${home}/fanout'`
box(`systemctl stop ${unit} 2>/dev/null; systemctl reset-failed ${unit} 2>/dev/null; true`)
const server=spawn('ssh',[...ssh,`systemd-run --pipe --quiet --collect --unit=${unit} ${settings} ${command}`],{stdio:['pipe','pipe','inherit']})
let over=false
const pass=(how,to)=>ports?`iptables -t nat -${how} PREROUTING -p tcp --dport ${door}:${door+ports-1} -j REDIRECT --to-ports ${to};`:''
let info
async function end(code){over=true;try{if(info)box(pass('D',info.port)||'true')}catch{}try{box(`systemctl stop ${unit} blood-sync-load 2>/dev/null; rm -f ${home}/access ${home}/plan; rm -rf /var/lib/private/${unit} /var/lib/${unit}`)}catch{}rmSync(dir,{recursive:true,force:true});process.exit(code)}
const fail=async why=>{if(over)return;console.log(mode,people,'FAILED',why);if(OUT)appendFileSync(OUT,JSON.stringify({at:new Date().toISOString(),mode,people:+people,rate:+rate,failed:true,why:String(why)})+'\n');await end(1)}
server.on('exit',c=>fail('server ended '+c));process.on('unhandledRejection',e=>fail(e?.message??e));process.on('SIGTERM',()=>fail('stopped'))
setTimeout(()=>fail('took too long'),(+process.env.LIMIT||220)*1000)
const answers=createInterface({input:server.stdout})[Symbol.asyncIterator]();info=JSON.parse((await answers.next()).value);if(ports)box(pass('A',info.port));if(tokens)info.tokens=tokens
writeFileSync(dir+'/info',JSON.stringify(info))
const name=mode==='nosave'?'blood-nosave':'blood',env={...process.env,INFO:dir+'/info',TLS:'1',WARM:String(warm)};if(LOCAL)delete env.REMOTE
const forward=how=>LOCAL&&execFileSync('ssh',['-O',how,'-L',`127.0.0.1:${info.port}:127.0.0.1:${info.port}`,...ssh],{stdio:'ignore'})
forward('forward')
try{execFileSync(process.execPath,[bin+'/npm/plan.mjs',name,dir+'/plan',String(info.port),people,per,String(Math.max(3,Math.ceil(rate*seconds/people*3))),bytes],{stdio:['ignore','inherit','inherit'],env})}catch(e){await fail(e.message)}finally{forward('cancel')}
if(LOCAL)await new Promise((ok,no)=>{const up=spawn('sh',['-c','gzip -1 < "$0" | ssh "$@"',dir+'/plan',...ssh,`gunzip > ${home}/plan`],{stdio:['ignore','ignore','inherit']});up.on('exit',c=>c?no(Error('upload')):ok())})
const t0=Date.now(),load=LOCAL?spawn('ssh',[...ssh,`systemd-run --pipe --quiet --collect --unit=blood-sync-load -p MemoryMax=${process.env.LOAD_MIB??450}M -p MemorySwapMax=0 -p LimitNOFILE=65536 -E TLS=1 -E SMALL=1 -E WARM=${warm} ${home}/crowd ${home}/plan ${info.port} ${rate} ${seconds} 2`],{stdio:['pipe','pipe','inherit']}):spawn(bin+'/crowd-remote',[dir+'/plan',String(ports?door:info.port),rate,seconds,process.env.THREADS??'16'],{stdio:['pipe','pipe','inherit'],env:{...env,PORTS:String(ports||1),BEAT:process.env.BEAT??'5'}})
const said=createInterface({input:load.stdout})[Symbol.asyncIterator](),first=await said.next();if(first.value!=='ready')await fail('clients could not connect')
const connected=(Date.now()-t0)/1000;await sleep(2500)
const look=()=>{const [cpu,stat,mem,net,load]=box(`g=/sys/fs/cgroup/system.slice/${unit}.service; awk '{print $2}' $g/cpu.stat | head -3 | tr '\\n' ' '; echo; head -1 /proc/stat; echo $(awk '/^(anon|kernel|sock) /{print $2}' $g/memory.stat) $(awk '/MemAvailable/{print $2}' /proc/meminfo); awk '$1!="lo:"&&/:/{r+=$2;t+=$10}END{print r,t}' /proc/net/dev; ${LOCAL?"awk '{print $2}' /sys/fs/cgroup/system.slice/blood-sync-load.service/cpu.stat | head -1":'echo 0'}`).trim().split('\n').map(l=>l.trim().split(/\s+/));return {at:Date.now(),own:+cpu[0],all:stat.slice(1,9).map(Number),anon:mem[0]/1048576,whole:(+mem[0]+ +mem[1]+ +mem[2])/1048576,free:mem.at(-1)/1024,out:+net[1],load:+load[0]}}
const rest=look(),trips=[];const ping=LOCAL?null:spawn('ping',['-i','0.2',REMOTE],{stdio:['ignore','pipe','ignore']});if(ping)createInterface({input:ping.stdout}).on('line',l=>{const m=l.match(/time=([\d.]+)/);if(m)trips.push(+m[1])})
load.stdin.write('go\n');await sleep(warm*1000);const a=look();await sleep((seconds-warm)*1000-500);const b=look()
await said.next();ping?.kill();const answer=said.next()
if(LATE&&!await Promise.race([answer.then(()=>true),sleep(4000,false)])){const own=execFileSync('ss',['-tinO','dst',REMOTE],{encoding:'utf8',maxBuffer:1<<26});writeFileSync(`${LATE}/${mode}-${rate}-${Date.now()}`,'SERVER\n'+box(`ss -tinOem sport = :${info.port}`)+'\nCLIENT\n'+own)}
const line=(await answer).value;if(!line)await fail('load failed')
const r=JSON.parse(line),spent=(b.at-a.at)/1000,busy=b.all.map((v,i)=>v-a.all[i]),sum=busy.reduce((x,y)=>x+y,0)
const row={from:LOCAL?'server':'internet',at:new Date().toISOString(),mode,people:+people,per:+per,rate:+rate,seconds:+seconds,warm,connectSeconds:connected,...r,serverBusy:+((sum-busy[3]-busy[4])/sum*100).toFixed(1),stolen:+(busy[7]/sum*100).toFixed(1),loadCpu:+((b.load-a.load)/1e4/spent).toFixed(1),ownCpu:+((b.own-a.own)/1e4/spent).toFixed(1),idleMiB:+rest.anon.toFixed(1),idleWholeMiB:+rest.whole.toFixed(1),peakMiB:+Math.max(a.anon,b.anon).toFixed(1),freeMiB:+b.free.toFixed(0),...trips.length?{ports:ports||1,trip50:trips.sort((x,y)=>x-y)[trips.length>>1],trip95:trips[Math.floor(trips.length*.95)]}:{},mbit:+((b.out-a.out)*8/1e6/spent).toFixed(1)}
console.log(mode.padEnd(8),`${people} people, ${rate}/s | joined in ${connected.toFixed(1)} s | p50 ${r.p50} p95 ${r.p95} p99 ${r.p99} max ${r.max} ms | server busy ${row.serverBusy}% (ours ${row.ownCpu}%, ${LOCAL?`load program ${row.loadCpu}%, `:''}stolen ${row.stolen}%) | idle ${row.idleMiB} MiB (with network ${row.idleWholeMiB}) peak ${row.peakMiB}, free ${row.freeMiB} | ${row.mbit} Mbit/s |${row.trip50?` ping ${row.trip50}/${row.trip95} ms |`:''}`,r.got===r.expected?'all delivered':`DELIVERED ${r.got} of ${r.expected}`,r.closed?'closed '+r.closed:'')
if(mode!=='nosave'){over=true;server.stdin.end();const last=JSON.parse((await Promise.race([answers.next(),sleep(15000,{value:'{}'})])).value??'{}').final?.gateway;if(last){const {committed,rejected,overload,storageErrors,slow,conflicts,commitMs}=last;row.gateway={committed,rejected,overload,storageErrors,slow,conflicts,commitMs};console.log('   gateway',JSON.stringify(row.gateway))}}
if(OUT)appendFileSync(OUT,JSON.stringify(row)+'\n')
await end(0)
