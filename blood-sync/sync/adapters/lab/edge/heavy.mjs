import {spawn} from 'node:child_process'
import {createInterface} from 'node:readline'
import {readFileSync,writeFileSync,mkdtempSync,rmSync} from 'node:fs'
import {tmpdir} from 'node:os'
import {once} from 'node:events'
import {fileURLToPath} from 'node:url'
import assert from 'node:assert/strict'

const env=process.env,here=fileURLToPath(new URL('.',import.meta.url)),[relayBin,crowdBin]=process.argv.slice(2)
const scope=['--user','--scope','-q','-p','MemorySwapMax=0','-p','MemoryMax='+(env.MEM??'1G')]
if(env.SERVER_NET)scope.push('nsenter','--net='+env.SERVER_NET)
if(env.CORES)scope.push('taskset','-c',env.CORES)
const server=spawn('systemd-run',[...scope,process.execPath,'--max-old-space-size='+(env.HEAP??192),'--max-semi-space-size='+(env.SEMI??4),here+'heavy-serve.mjs',relayBin],
  {stdio:['pipe','pipe','inherit'],env:{...env,MALLOC_ARENA_MAX:'2'}})
server.once('exit',code=>{if(code){console.error('server stopped',code);process.exit(1)}})
const lines=createInterface({input:server.stdout}),info=JSON.parse((await once(lines,'line'))[0])
let final;lines.on('line',l=>{final=JSON.parse(l).final})
const dir=mkdtempSync(tmpdir()+'/crowd-');writeFileSync(dir+'/ca',info.certificate)
const group='/sys/fs/cgroup'+readFileSync('/proc/'+info.pid+'/cgroup','utf8').trim().slice(3)
const cores=(env.CORES??'').split(',').filter(Boolean).flatMap(p=>{const [a,b=a]=p.split('-').map(Number);return Array.from({length:b-a+1},(_,i)=>a+i)})
const busy=()=>{const s=readFileSync('/proc/stat','utf8').split('\n');return cores.reduce((n,c)=>{const v=s.find(l=>l.startsWith('cpu'+c+' ')).split(' ').slice(1).map(Number);return n+10*(v[0]+v[1]+v[2]+v[5]+v[6])},0)}
const memory=()=>Number(readFileSync(group+'/memory.current'))/1048576
const split=()=>Object.fromEntries(readFileSync(group+'/cgroup.procs','utf8').trim().split('\n').map(pid=>{
  const [,name,rest]=readFileSync('/proc/'+pid+'/stat','utf8').match(/\((.*)\) (.*)/),v=rest.split(' ')
  return [pid,{name,cpu:10*(+v[11]+ +v[12]),rss:Math.round(v[21]*4096/1048576)}]
}))
const [bin,args]=env.LOAD_CORES?['taskset',['-c',env.LOAD_CORES,crowdBin]]:[crowdBin,[]]
const crowd=spawn(bin,[...args,String(info.port),dir+'/ca',info.sizes.join(',')],{stdio:['pipe','pipe','inherit']})
const crowdExit=once(crowd,'close');crowd.stdin.end(info.tokens)
const said=createInterface({input:crowd.stdout})[Symbol.asyncIterator]()
const timer=setTimeout(()=>{console.error('timeout');crowd.kill();server.kill();process.exit(2)},Number(env.TIMEOUT??90000))
assert.equal((await said.next()).value,'ready')
await new Promise(r=>setTimeout(r,1800))
const idle=memory(),idleSplit=split(),start=Date.now(),cpu=busy(),first=split()
const peaks=[];const watch=setInterval(()=>peaks.push(memory()),250)
assert.equal((await said.next()).value,'done')
const seconds=(Date.now()-start)/1000,used=busy()-cpu,after=split();clearInterval(watch)
const result=JSON.parse((await said.next()).value);assert.equal((await crowdExit)[0],0)
server.stdin.end();await once(server,'close');clearTimeout(timer);rmSync(dir,{recursive:true})
assert.equal(final.gateway.committed,result.edits)
console.log(JSON.stringify({cores:env.CORES,lanes:Number(env.LANES??1),direct:env.DIRECT==='1',regions:env.REGIONS,...result,seconds:+seconds.toFixed(1),
  corePercent:Math.round(used/seconds/10),idleMiB:Math.round(idle),peakMiB:Math.round(Math.max(...peaks)),
  processes:Object.entries(after).map(([pid,a])=>({name:a.name,cpu:Math.round((a.cpu-(first[pid]?.cpu??0))/seconds/10),idleRss:idleSplit[pid]?.rss,rss:a.rss})),
  level:Number(env.DEFLATE_LEVEL??4),wireMiB:Math.round(final.relay.bytes/1048576),packed:final.relay.packed,commits:final.gateway.sharedCommits,slow:final.relay.slow,gatewaySlow:final.gateway.slow}))
process.exit(0)
