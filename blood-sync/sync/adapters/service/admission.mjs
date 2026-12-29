import {createServer} from 'node:net'

// Spread TLS work across event-loop turns. Under a reconnect storm, established
// sessions must still get CPU to drain write receipts and answer heartbeats.
export function admission(tls,capacity,{batch=6,interval=10,queue=1024,timeout=5000}={}){
  const pending=new Map(),active=new Set()
  let timer,closed=false,rejected=0,peak=0
  const listener=createServer({pauseOnConnect:true},socket=>{
    if(closed||pending.size>=queue){rejected++;socket.destroy();return}
    const forget=()=>pending.delete(socket)
    const error=()=>socket.destroy()
    socket.once('error',error)
    socket.once('close',forget)
    pending.set(socket,{forget,error,until:performance.now()+timeout})
    peak=Math.max(peak,pending.size)
    timer??=setTimeout(pump,interval)
  })
  listener.maxConnections=capacity+queue+256
  function pump(){
    timer=undefined
    let n=0
    for(const [socket,info] of pending){
      pending.delete(socket)
      socket.off('close',info.forget)
      socket.off('error',info.error)
      if(socket.destroyed)continue
      if(performance.now()>info.until){rejected++;socket.destroy();continue}
      active.add(socket)
      socket.once('close',()=>active.delete(socket))
      socket.setNoDelay(true)
      tls.emit('connection',socket)
      socket.resume()
      if(++n===batch)break
    }
    if(pending.size)timer=setTimeout(pump,interval)
  }
  return {
    listener,stats:()=>({handshakeQueue:pending.size,handshakeQueuePeak:peak,handshakeRejected:rejected}),
    stop(){
      closed=true;listener.close();clearTimeout(timer)
      for(const s of pending.keys())s.destroy()
      pending.clear()
    },
    destroy(){for(const s of active)s.destroy()}
  }
}
