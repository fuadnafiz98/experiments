import {spawn} from 'node:child_process'
import {createInterface} from 'node:readline'
import {once} from 'node:events'
import assert from 'node:assert/strict'
import {fixture,credential} from '../../service/fixture.mjs'
import {digest} from '../../service/gateway.mjs'
import {proxy} from './proxy.mjs'

const host=process.env.HOST??'127.0.0.1'
const rooms=Number(process.env.ROOMS??100),readers=Number(process.env.READERS??99)
const writers=Array.from({length:rooms},(_,i)=>credential('w'+i,['r'+i]))
const [wallRooms,people]=(process.env.WALL??'0x0').split('x').map(Number)
const wall=Array.from({length:wallRooms*people},(_,i)=>{
  const screen=Math.floor(i/people)
  return {screen,...credential('p'+i,['s'+screen])}
})
const wallTopics=new Set(Array.from({length:wallRooms},(_,i)=>digest(JSON.stringify(['one','s'+i]))))
const f=await fixture([...writers,...wall],{host,packed:true,window:Number(process.env.WINDOW??1),relayed:topic=>wallTopics.has(topic),gather:process.env.GATHER!=='0',linger:Number(process.env.LINGER??0)})
const front=process.env.FRONT,behind=front&&front!=='nginx-pass'
const relay=spawn(process.argv[2],[f.dir+'/cert',f.dir+'/key','0',front?'127.0.0.1':host],{stdio:['pipe','pipe','inherit'],env:{...process.env,...behind&&{BEHIND_PROXY:'1'}}})
const topics=new Map(writers.map((w,i)=>[digest(JSON.stringify(['one','r'+i])),i]))
for(const {screen} of wall)topics.set(digest(JSON.stringify(['one','s'+screen])),rooms+screen)
function message(type,body){
  const b=Buffer.allocUnsafe(5+body.length)
  b.writeUInt32LE(body.length+1);b[4]=type.charCodeAt();body.copy(b,5)
  return b
}
for(const name of ['append','appendRooms']){
  const call=f.store[name].bind(f.store)
  f.store[name]=async(...args)=>{
    const receipts=await call(...args),out=[]
    const rows=name==='append'?args[1].map(r=>[args[0],...r]):args[0]
    assert.equal(receipts.length,rows.length)
    rows.forEach(([topic,,data],i)=>{
      if(receipts[i].replayed)return
      const head=Buffer.allocUnsafe(5)
      head.writeUInt32LE(topics.get(topic));head[4]=2
      out.push(message('E',Buffer.concat([head,data])))
    })
    if(out.length)relay.stdin.write(Buffer.concat(out))
    return receipts
  }
}
const tokens=[]
function grant(room,write){
  const {token,entry}=credential('reader',['r'])
  const b=Buffer.alloc(37)
  b.writeUInt32LE(room);b[4]=write?1:0;Buffer.from(entry.hash,'hex').copy(b,5)
  relay.stdin.write(message('G',b))
  return token
}
for(let i=0;i<rooms*readers;i++)tokens.push(grant(Math.floor(i/readers),false))
const lines=createInterface({input:relay.stdout})
let last
const {port}=JSON.parse((await once(lines,'line'))[0])
lines.on('line',l=>{last=l;process.stdout.write('{"relay":'+l+'}\n')})
const outer=front?await proxy(front,{dir:f.dir,host,port}):null
process.stdout.write(JSON.stringify({url:f.url,ca:f.dir+'/cert',certificate:f.ca.toString(),port:outer?.port??port,pid:process.pid,relayPid:relay.pid,
  writers:writers.map(w=>w.token),tokens:tokens.join(''),
  wall:wall.map(({screen,token})=>({screen,write:token,live:grant(rooms+screen,true)}))})+'\n')
process.stdin.resume()
await Promise.race([once(process.stdin,'end'),once(relay,'exit').then(([code])=>{throw Error('relay stopped '+code)})])
outer?.stop()
relay.stdin.end()
await once(relay,'close')
const {committed,connections,overload,sharedCommits}=f.app.stats()
await f.close()
process.stdout.write(JSON.stringify({final:{sharedCommits,committed,connections,overload,nodePeakKiB:process.resourceUsage().maxRSS,relay:JSON.parse(last)}})+'\n')
