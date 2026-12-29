import net from 'node:net'
import {once} from 'node:events'
import {Transform} from 'node:stream'

// Model one 64 kbit/s link in each direction per selected peer. Serialize
// encrypted byte chunks at 8 bytes/ms, then account for propagation delay.
function direction(){
  let next=0
  return new Transform({highWaterMark:4096,transform(bytes,_,done){
    const now=performance.now()
    next=Math.max(now,next)+bytes.length/8
    setTimeout(()=>done(null,bytes),Math.max(1,next-now+200))
  }})
}
export async function shape(url){
  const sockets=new Set()
  const server=net.createServer(client=>{
    const target=net.connect(Number(new URL(url).port),'127.0.0.1')
    sockets.add(client)
    const stop=()=>{client.destroy();target.destroy();sockets.delete(client)}
    for(const s of [client,target])s.on('error',stop).on('close',stop)
    client.pipe(direction()).pipe(target)
    target.pipe(direction()).pipe(client)
  })
  server.listen(0,'127.0.0.1')
  await once(server,'listening')
  return {url:'wss://127.0.0.1:'+server.address().port,stop(){
    server.close();for(const s of sockets)s.destroy()
  }}
}
