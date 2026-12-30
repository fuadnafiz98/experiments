import {spawn} from 'node:child_process'
import {createInterface} from 'node:readline'
import {once} from 'node:events'
import {fixture,credential} from '../../service/fixture.mjs'
import {digest} from '../../service/gateway.mjs'
import {Rooms} from '../../rooms.mjs'
import {existsSync} from 'node:fs'

const host=process.env.HOST??'127.0.0.1',direct=process.env.DIRECT==='1'
const sizes=(process.env.CROWD??'1x2000,10x200,100x40,250x8').split(',').flatMap(p=>{const [n,size]=p.split('x').map(Number);return Array(n).fill(size)})
const people=sizes.flatMap((size,room)=>Array.from({length:size},(_,i)=>({room,...credential('u'+room+'-'+i,['r'+room])})))
const early=process.env.EARLY==='1',word=n=>{const b=Buffer.allocUnsafe(8);b.writeBigUInt64LE(n);return b}
const place=topic=>{const b=Buffer.allocUnsafe(4);b.writeUInt32LE(topics.get(topic));return b}
const event=(topic,...body)=>{const head=Buffer.allocUnsafe(5);head.writeUInt32LE(topics.get(topic));head[4]=2;message('E',head,...body)}
const ahead={
  aware:link=>message('W',ids.get(link)),
  show:(topic,tag,data)=>event(topic,word(2n<<62n|tag),data),
  withdraw:(topic,tag)=>event(topic,word(3n<<62n|tag)),
  saved(topic,tag,seq,data,replayed){
    if(tag===undefined&&!replayed)return event(topic,word(seq),data)
    message(replayed?'R':'S',place(topic),word(tag??0n),word(seq),data)
  }
}
function grant(hash,entry){
  const b=Buffer.alloc(45);b.writeUInt32LE(Number([...entry.rooms][0].slice(1)));b[4]=3;Buffer.from(hash,'hex').copy(b,5);b.writeBigUInt64LE(BigInt(entry.expires),37);message('G',b)
}
function access(hash,entry){
  message('X',Buffer.from(hash,'hex'));hashes.delete(hash)
  if(entry){hashes.set(hash,[...entry.rooms][0]);grant(hash,entry)}
}
const kept=process.env.STORE,shards=Number(process.env.SHARDS??1)
const store=kept?await Rooms.open(kept,existsSync(kept)?undefined:shards):undefined
store?.supervise()
const f=await fixture(people,{access,...store&&{store},early:early?ahead:null,shards,host,packed:true,gather:true,linger:Number(process.env.LINGER??0),window:8,relayed:()=>!direct,catchupBytes:16384,
  capacity:people.length+100})
const relay=spawn(process.argv[2],[f.dir+'/cert',f.dir+'/key','0',host],{stdio:['pipe','pipe','inherit','pipe'],env:{...process.env,TUNNEL_FD:'3'}})
const topics=new Map(sizes.map((_,i)=>[digest(JSON.stringify(['one','r'+i])),i]))
function message(type,...body){
  const size=body.reduce((n,b)=>n+b.length,0),head=Buffer.allocUnsafe(5)
  head.writeUInt32LE(size+1);head[4]=type.charCodeAt()
  relay.stdin.write(Buffer.concat([head,...body],size+5))
}
const hashes=new Map(people.map(p=>[p.entry.hash,'r'+p.room]))
for(const {entry} of people)grant(entry.hash,entry)
for(const name of ['append','appendRooms']){
  const call=f.store[name].bind(f.store)
  f.store[name]=async(...args)=>{
    const rows=name==='append'?args[1].map(r=>[args[0],...r]):args[0]
    let receipts
    try{receipts=await call(...args)}catch(e){
      if(e.message!=='conflict'&&!direct)for(const topic of new Set(rows.map(r=>r[0])))
        message('U',place(topic),Buffer.from(JSON.stringify({v:1,room:'r'+topics.get(topic),g:f.store.generations[f.store.route(topic)],op:'changed',head:'0'})))
      throw e
    }
    if(!direct&&!early)rows.forEach(([topic,,data],i)=>{
      if(receipts[i].replayed)return
      const head=Buffer.allocUnsafe(13)
      head.writeUInt32LE(topics.get(topic));head[4]=2;head.writeBigUInt64LE(BigInt(receipts[i].seq),5)
      message('E',head,data)
    })
    return receipts
  }
}
const links=new Map(),ids=new Map(),uplink=relay.stdio[3]
let waiting=[],size=0
function take(n){
  if(waiting[0].length<n)waiting=[Buffer.concat(waiting)]
  const b=waiting[0].subarray(0,n)
  waiting[0]=waiting[0].subarray(n);size-=n
  if(!waiting[0].length)waiting.shift()
  return b
}
let need=0
uplink.on('data',chunk=>{
  waiting.push(chunk);size+=chunk.length
  for(;;){
    if(!need){if(size<4)return;need=take(4).readUInt32LE()}
    if(size<need)return
    const b=take(need);need=0
    const type=b[0],id=b.readBigUInt64LE(1)
    if(type===84){const link=links.get(id);if(link)f.app.receive(link,b.toString('utf8',9))}
    else if(type===81){const link=links.get(id);link?.detach();links.delete(id);ids.delete(link)}
    else{
      const raw=Buffer.from(b.subarray(1,9)),hash=b.toString('hex',13)
      const link=f.app.attach(hash,hashes.get(hash),{reply:text=>message('A',raw,Buffer.isBuffer(text)?text:Buffer.from(text)),close:()=>message('K',raw)})
      if(link){links.set(id,link);ids.set(link,raw)}else message('K',raw)
    }
  }
})
const lines=createInterface({input:relay.stdout})
const {port}=JSON.parse((await once(lines,'line'))[0])
let last
lines.on('line',l=>{last=l})
process.stdout.write(JSON.stringify({port:direct?Number(new URL(f.url).port):port,certificate:f.ca.toString(),pid:process.pid,sizes,tokens:people.map(p=>p.token).join('')})+'\n')
process.stdin.resume()
await Promise.race([once(process.stdin,'end'),once(relay,'exit').then(([code])=>{throw Error('relay stopped '+code)})])
relay.stdin.end();await once(relay,'close')
const stats=f.app.stats();await f.close();await store?.close()
process.stdout.write(JSON.stringify({final:{gateway:stats,nodePeakMiB:process.resourceUsage().maxRSS>>10,relay:JSON.parse(last)}})+'\n')
process.exit(0)
