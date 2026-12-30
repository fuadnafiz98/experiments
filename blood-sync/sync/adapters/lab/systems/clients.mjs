import {readFileSync} from 'node:fs'
import {once} from 'node:events'
const [name,file,index,count,people,per,rate,seconds]=process.argv.slice(2).map((v,i)=>i>1?+v:v)
const system=await import(new URL('./'+name+'.mjs',import.meta.url)),info=JSON.parse(readFileSync(file))
const micros=()=>Number(process.hrtime.bigint()/1000n),late=[],saved=[],mine=[],warm=Number(process.env.WARM??0)*1000
let got=0,from=0
const filler=Array.from({length:256},(_,i)=>'abcdefghijklmnopqrstuvwxyz ,.'[(i*7+3)%29]).join('')
const say=value=>process.stdout.write('@@'+JSON.stringify(value)+'\n')
let received=Date.now()
process.on('unhandledRejection',e=>{console.error(e);process.exit(1)})
async function join(i){
  const known=new Set(),me='p'+i
  const seen=text=>{
    if(typeof text!=='string')return
    for(const [,when,who,n] of text.matchAll(/@T(\d{18}):(p\d+):(\d+);/g)){
      const id=who+':'+n
      if(who===me||known.has(id))continue
      known.add(id);got++;if(Number(when)>=from)late.push(micros()-Number(when));received=Date.now()
    }
  }
  const person=await system.open(info,'room'+Math.floor(i/per),me,seen)
  mine.push({person,me,n:0})
}
const all=[];for(let i=index;i<people;i+=count)all.push(i)
for(let at=0;at<all.length;at+=5)await Promise.all(all.slice(at,at+5).map(join))
say('ready');await once(process.stdin,'data')
let sent=0,failed=0,why
let before=process.cpuUsage(),since=performance.now()
const start=since;from=micros()+warm*1000
setTimeout(()=>{before=process.cpuUsage();since=performance.now()},warm)
const gap=1000*count/rate,waiting=[]
for(let k=0;;k++){
  const due=(k+(index+.5)/count)*gap
  if(due>=seconds*1000)break
  await new Promise(r=>setTimeout(r,Math.max(0,start+due-performance.now())))
  const p=mine[Math.floor(Math.random()*mine.length)],n=p.n++,head=`@T${String(micros()).padStart(18,'0')}:${p.me}:${n};`
  const at=micros()
  sent++;waiting.push((async()=>{await p.person.edit(p.me+'x'+n,head+filler.slice(head.length));if(system.confirms&&at>=from)saved.push(micros()-at)})().catch(e=>{failed++;why??=String(e?.message??e).slice(0,200)}))
}
const spent=process.cpuUsage(before),busy=(spent.user+spent.system)/1000/(performance.now()-since)
await Promise.race([Promise.all(waiting),new Promise(r=>setTimeout(r,10000))])
received=Date.now()
const most=Date.now()+15000
while(Date.now()-received<3000&&Date.now()<most)await new Promise(r=>setTimeout(r,100))
say({sent,failed,why,late,saved,got,busy});setTimeout(()=>process.exit(0),100)
