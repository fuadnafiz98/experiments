import {setTimeout as delay} from 'node:timers/promises'
import {spawn} from 'node:child_process'
import {once} from 'node:events'
import {mkdir,readFile,writeFile} from 'node:fs/promises'
import {join} from 'node:path'
import {fileURLToPath} from 'node:url'
import {createHash} from 'node:crypto'
import {deflateRawSync,inflateRawSync} from 'node:zlib'
import * as Y from 'yjs'

const worker=fileURLToPath(new URL('./build/worker',import.meta.url))
function check(ok,msg='invalid data'){if(!ok)throw new Error(msg)}
function bytes(x){
  const b=Buffer.from(x)
  check(b.length>=1&&b.length<=128,'identifier size')
  return b
}
const failures=['','conflict','cursor ahead','storage error','invalid request']
class Shard {
  constructor(path,token,readers=1){
    this.proc=spawn(worker,[path,token,String(readers)],{stdio:['pipe','pipe','inherit']})
    this.closed=once(this.proc,'close').catch(()=>[-1])
    this.proc.stdin.on('error',()=>this.proc.kill())
    this.calls=new Map()
    this.next=0
    this.pending=0
    this.reads=0
    this.writes=0
    this.parts=[]
    this.size=0
    this.need=16
    this.generation=new Promise((resolve,reject)=>{this.greet=resolve;this.refuse=reject})
    this.generation.catch(()=>{})
    this.proc.stdout.on('data',b=>{
      this.parts.push(b);this.size+=b.length
      if(this.size>=this.need)try{this.receive()}catch{this.proc.kill()}
    })
    this.closed.then(()=>{
      const error=new Error('worker stopped')
      this.refuse(error)
      for(const call of this.calls.values())this.settle(call,error)
    })
  }
  receive(){
    let all=Buffer.concat(this.parts)
    if(this.greet){
      this.greet(all.subarray(0,16).toString('hex'));this.greet=null
      all=all.subarray(16)
    }
    this.need=4
    while(all.length>=4){
      const size=all.readUInt32LE()
      check(size>=5&&size<=65554)
      if(all.length<4+size){this.need=4+size;break}
      const call=this.calls.get(all.readUInt32LE(4)),status=all[8]
      check(call)
      this.settle(call,status?new Error(failures[status]??'worker error'):null,all.subarray(9,4+size))
      all=all.subarray(4+size)
    }
    this.parts=[all];this.size=all.length
  }
  settle(call,error,reply){
    this.calls.delete(call.id);clearTimeout(call.timer)
    this.pending-=call.cost;this[call.lane]--
    if(error)call.reject(error)
    else call.resolve(reply)
    if(!this.calls.size)this.idle?.()
  }
  async ready(){return this.generation}
  async call(lane,body){
    check(!this.closing&&this[lane]<256&&this.pending+body.length<=4194304,'shard busy or closed')
    check(!this.proc.stdin.destroyed,'shard offline')
    return new Promise((resolve,reject)=>{
      const id=this.next=(this.next+1)>>>0
      this.calls.set(id,{id,lane,cost:body.length,resolve,reject,timer:setTimeout(()=>this.proc.kill(),15000)})
      this[lane]++;this.pending+=body.length
      const head=Buffer.alloc(8);head.writeUInt32LE(body.length+4);head.writeUInt32LE(id,4)
      this.proc.stdin.write(Buffer.concat([head,body]))
    })
  }
  async close(){
    this.closing=true
    if(this.calls.size)await new Promise(resolve=>{this.idle=resolve})
    this.proc.stdin.end();await this.closed
  }
}
function header(room,count){
  const b=Buffer.alloc(3);b[0]=room.length;b.writeUInt16LE(count,1)
  return [b,room]
}
function decode(page,cursor){
  let at=1
  function read(){
    let n=0n
    for(let i=0n;i<9n;i++){
      check(at<page.length)
      const b=page[at++]
      n|=BigInt(b&127)<<(7n*i)
      if(b<128){check(i===0n||b!==0);return n}
    }
    throw new Error('varint')
  }
  check(page[0]===1)
  const head=read(),deltas=[]
  while(at<page.length){
    const size=Number(read())
    check(size<=65536&&at+size<=page.length&&deltas.length<4096)
    deltas.push(page.subarray(at,at+size));at+=size
  }
  const next=cursor+BigInt(deltas.length)
  check(next<=head&&(next===head||next>cursor))
  return {head,next,deltas}
}
export class Rooms {
  static async open(dir,createCount){
    const manifest=join(dir,'shards.json')
    if(createCount!==undefined){
      check(Number.isInteger(createCount)&&createCount>=1&&createCount<=32)
      await mkdir(dir,{mode:0o700})
    }
    const spec=createCount?{format:1,count:createCount,generations:[]}:JSON.parse(await readFile(manifest))
    check(spec.format===1&&Number.isInteger(spec.count)&&spec.count>0&&spec.count<=32)
    check(createCount||spec.generations.length===spec.count,'inconsistent shard map')
    const rooms=new Rooms()
    rooms.shards=[]
    rooms.directory=dir
    try{
      for(let i=0;i<spec.count;i++){
        const token=join(dir,i+'.generation')
        const s=new Shard(join(dir,i+'.db'),createCount?'init':token)
        rooms.shards.push(s)
        const id=await s.ready()
        if(createCount){
          await writeFile(token,Buffer.from(id,'hex'),{flag:'wx'})
          spec.generations.push(id)
        }else check(id===spec.generations[i],'wrong shard history')
      }
      if(createCount)await writeFile(manifest,JSON.stringify(spec),{flag:'wx'})
      rooms.generations=Object.freeze(spec.generations)
      return rooms
    }catch(e){await rooms.close();throw e}
  }
  available(i){
    const s=this.shards[i]
    return !this.stopping&&!s.closing&&s.proc.exitCode===null&&s.proc.signalCode===null&&!s.proc.stdin.destroyed
  }
  get healthy(){return this.shards.every((_,i)=>this.available(i))}
  get serving(){return this.supervisors?this.shards.some((_,i)=>this.available(i)):this.healthy}
  supervise(){
    check(!this.supervisors&&!this.stopping)
    this.abort=new AbortController()
    this.workers=this.shards.map(()=>({restarts:0,quarantined:false}))
    this.supervisors=this.shards.map((s,i)=>this.watch(i,s))
  }
  async watch(i,current){
    const stats=this.workers[i],attempts=[]
    while(!this.stopping){
      // Never overlap two writers. Wait for process exit and closed pipes.
      await current.closed
      if(this.stopping)return
      current.closing=true
      while(!this.stopping){
        while(attempts.length&&performance.now()-attempts[0]>60000)attempts.shift()
        if(attempts.length>=3){stats.quarantined=true;return}
        await delay(150*2**attempts.length,null,{signal:this.abort.signal}).catch(()=>{})
        if(this.stopping)return
        attempts.push(performance.now())
        stats.restarts++
        const candidate=new Shard(join(this.directory,i+'.db'),join(this.directory,i+'.generation'))
        const timeout=setTimeout(()=>candidate.proc.kill('SIGKILL'),5000)
        try{
          const generation=await candidate.ready()
          if(generation!==this.generations[i])stats.quarantined=true
          if(this.stopping||stats.quarantined){await candidate.close();return}
          this.shards[i]=current=candidate
          break
        }catch{
          candidate.proc.kill()
          await candidate.closed
        }finally{clearTimeout(timeout)}
      }
    }
  }
  route(room){return createHash('sha256').update(bytes(room)).digest().readUInt32BE()%this.shards.length}
  async append(room,entries){
    check(entries.length>0&&entries.length<=256)
    const parts=header(bytes(room),entries.length)
    let total=0
    for(const [key,value] of entries){
      const k=bytes(key)
      check(value instanceof Uint8Array&&value.length<=65536)
      total+=value.length;check(total<=1048576)
      const h=Buffer.alloc(5);h[0]=k.length;h.writeUInt32LE(value.length,1)
      parts.push(h,k,value)
    }
    const b=await this.shards[this.route(room)].call('writes',Buffer.concat(parts))
    check(b.length===entries.length*9)
    return entries.map((_,i)=>({seq:b.readBigUInt64LE(i*9),replayed:!!b[i*9+8]}))
  }
  // An empty room in this private IPC format selects per-entry room IDs.
  async appendRooms(entries){
    check(entries.length>0&&entries.length<=64)
    const route=this.route(entries[0][0])
    const parts=header(Buffer.alloc(0),entries.length)
    let total=0
    for(const [room,key,data] of entries){
      const r=bytes(room),k=bytes(key)
      check(this.route(r)===route,'cross-shard group')
      check(data instanceof Uint8Array&&data.length<=65536)
      total+=data.length;check(total<=1048576)
      const h=Buffer.alloc(5);h[0]=k.length;h.writeUInt32LE(data.length,1)
      parts.push(Buffer.of(r.length),r,h,k,data)
    }
    const b=await this.shards[route].call('writes',Buffer.concat(parts))
    check(b.length===entries.length*9)
    return entries.map((_,i)=>({seq:b.readBigUInt64LE(i*9),replayed:!!b[i*9+8]}))
  }
  async pull(room,after=0n,budget=65549){
    const offset=Buffer.alloc(12);offset.writeBigUInt64LE(after);offset.writeUInt32LE(budget,8)
    return decode(await this.shards[this.route(room)].call('reads',Buffer.concat([...header(bytes(room),0),offset])),after)
  }
  async close(){
    this.stopping=true
    this.abort?.abort()
    await Promise.all([...this.shards.map(s=>s.close()),...this.supervisors??[]])
  }
}

// One independent frame per update. No compression context shared across users.
export function pack(update){
  check(update instanceof Uint8Array&&update.length<=1048576)
  const zipped=update.length>=64?deflateRawSync(update,{level:1}):update
  const use=zipped.length<update.length
  const result=Buffer.concat([Buffer.of(use?1:0),use?zipped:update])
  check(result.length<=65536,'split large update before sending')
  return result
}
export function unpack(frame){
  check(frame.length>0&&frame.length<=65536&&frame[0]<=1)
  return frame[0]?inflateRawSync(frame.subarray(1),{maxOutputLength:1048576}):frame.subarray(1)
}
export function changes(doc,knownStateVector){return pack(Y.encodeStateAsUpdate(doc,knownStateVector))}
export async function syncDoc(rooms,room,doc,cursor=0n){
  let target
  do{
    const page=await rooms.pull(room,cursor)
    target??=page.head
    for(const delta of page.deltas)Y.applyUpdate(doc,unpack(delta),'remote')
    cursor=page.next
  }while(cursor<target)
  return cursor
}
