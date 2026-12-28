// Fixed-point, signed 16-bit positions. Reset per room/session before tick wrap.
function requireValue(ok){if(!ok)throw new RangeError('invalid motion data')}
const u16=n=>Number.isInteger(n)&&n>=0&&n<=65535
const coord=n=>Number.isInteger(n)&&n>=-32768&&n<=32767
const valid=p=>u16(p.id)&&coord(p.x)&&coord(p.y)

export class Grid {
  constructor(width=128){
    requireValue(Number.isInteger(width)&&width>0)
    this.width=width;this.cells=new Map();this.players=new Map()
  }
  key(x,y){return Math.floor(x/this.width)+','+Math.floor(y/this.width)}
  remove(id){
    const p=this.players.get(id)
    if(!p)return
    const k=this.key(p.x,p.y),cell=this.cells.get(k)
    cell.delete(id);if(!cell.size)this.cells.delete(k)
    this.players.delete(id)
  }
  update({id,x,y}){
    requireValue(valid({id,x,y}))
    this.remove(id)
    const p={id,x,y},k=this.key(x,y)
    if(!this.cells.has(k))this.cells.set(k,new Map())
    this.cells.get(k).set(id,p);this.players.set(id,p)
  }
  nearby(x,y,radius=this.width,limit=24){
    requireValue(coord(x)&&coord(y)&&Number.isFinite(radius)&&radius>=0&&radius<=this.width&&u16(limit)&&limit<=255)
    const candidates=[]
    for(let i=-1;i<=1;i++)for(let j=-1;j<=1;j++){
      const group=this.cells.get(this.key(x+i*this.width,y+j*this.width))
      if(group)for(const p of group.values()){
        const d=(p.x-x)**2+(p.y-y)**2
        if(d<=radius**2)candidates.push({...p,d})
      }
    }
    return candidates.sort((a,b)=>a.d-b.d||a.id-b.id).slice(0,limit)
  }
}

// Require consecutive good feedback before stepping up. Reserve half the
// observed bandwidth for reliable traffic and transport overhead.
export class Cadence {
  hz=10; good=0; last=-Infinity
  feedback({rttMs,loss,backlog,bytesPerSec,frameBytes}){
    requireValue([rttMs,loss,backlog,bytesPerSec,frameBytes].every(v=>Number.isFinite(v)&&v>=0)&&frameBytes>0&&loss<=1)
    const ceiling=Math.min(20,Math.floor(bytesPerSec/(2*frameBytes)))
    if(backlog>4*frameBytes||loss>.2)this.hz=0
    else if(rttMs>350||loss>.04||backlog>frameBytes)this.hz=Math.min(ceiling,5)
    else if(ceiling<this.hz)this.hz=ceiling
    else if(++this.good>=3)this.hz=Math.min(ceiling,this.hz+5)
    else return this.hz
    this.good=0;return this.hz
  }
  due(ms){
    if(!this.hz||ms-this.last<1000/this.hz)return false
    this.last=ms;return true
  }
}

// Every frame names the complete visibility set. Missing IDs leave the view.
// Delta records use only the named keyframe, never an intermediate delta.
export function encode(tick,players,base){
  requireValue(Number.isInteger(tick)&&tick>0&&tick<=0xffffffff&&players.length<=255&&(!base||base.tick<tick))
  const b=new Uint8Array(9+7*players.length),v=new DataView(b.buffer),seen=new Set()
  v.setUint32(0,tick);v.setUint32(4,base?.tick??0);b[8]=players.length
  let i=9
  for(const p of players){
    requireValue(valid(p)&&!seen.has(p.id));seen.add(p.id)
    const old=base?.players.get(p.id),dx=p.x-old?.x,dy=p.y-old?.y
    v.setUint16(i,p.id);i+=2
    if(Math.abs(dx)<=127&&Math.abs(dy)<=127){
      b[i++]=1;v.setInt8(i++,dx);v.setInt8(i++,dy)
    }else{
      b[i++]=0;v.setInt16(i,p.x);v.setInt16(i+2,p.y);i+=4
    }
  }
  return b.subarray(0,i)
}
export class Viewer {
  tick=0
  receive(frame){
    requireValue(frame instanceof Uint8Array&&frame.length>=9)
    const v=new DataView(frame.buffer,frame.byteOffset,frame.length)
    const tick=v.getUint32(0),ref=v.getUint32(4)
    if(tick<=this.tick)return 'stale'
    if(ref&&this.base?.tick!==ref)return 'resync'
    const players=new Map()
    let i=9
    for(let n=0;n<frame[8];n++){
      const id=v.getUint16(i);i+=2
      const type=frame[i++],old=this.base?.players.get(id)
      requireValue(!players.has(id)&&(type===0||(type===1&&ref&&old)))
      const x=type?old.x+v.getInt8(i):v.getInt16(i)
      const y=type?old.y+v.getInt8(i+1):v.getInt16(i+2)
      requireValue(coord(x)&&coord(y))
      i+=type?2:4;players.set(id,{id,x,y})
    }
    requireValue(i===frame.length)
    if(!ref)this.base={tick,players}
    this.tick=tick;this.players=players
    return 'applied'
  }
}

// One immutable encoded buffer per visibility group. Transports must consume
// read-only views. Keep only the newest frame and its reference keyframe.
export class Broadcast {
  state=new Viewer()
  publish(tick,players){
    const key=!this.key||tick-this.state.base.tick>=20
    const frame=encode(tick,players,key?undefined:this.state.base)
    requireValue(this.state.receive(frame)==='applied')
    if(key)this.key=frame
    this.latest=frame
  }
  send(peer,ms){
    if(!this.key||!peer.cadence.due(ms))return false
    const frame=peer.baseAck===this.state.base.tick?this.latest:this.key
    if(peer.bufferedAmount+frame.length>4096)return false
    peer.send(frame)
    return true
  }
}

// A fixed-step integrator is passed in by the game. Keep unacknowledged
// inputs so the authoritative correction can be replayed immediately.
export class Predictor {
  seq=0;ack=0;tick=0;pending=[]
  constructor(state,step){this.state=state;this.step=step}
  input(command){
    requireValue(this.pending.length<120)
    const saved=structuredClone(command)
    this.state=this.step(this.state,saved)
    this.pending.push(saved)
    return ++this.seq
  }
  reconcile(tick,ack,state){
    requireValue(Number.isSafeInteger(tick)&&Number.isSafeInteger(ack)&&ack<=this.seq)
    if(tick<=this.tick||ack<this.ack)return false
    const pending=this.pending.slice(ack-this.ack)
    this.state=pending.reduce((s,c)=>this.step(s,c),state)
    this.pending=pending;this.tick=tick;this.ack=ack
    return true
  }
}
