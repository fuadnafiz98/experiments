import {createServer} from 'node:http'
import {Server} from 'socket.io'
const http=createServer((q,r)=>r.end()),io=new Server(http,{transports:['websocket'],perMessageDeflate:false,serveClient:false})
io.on('connection',s=>{const room=s.handshake.query.room;s.join(room);s.on('edit',data=>io.to(room).emit('edit',data))})
http.listen(+process.argv[2],'127.0.0.1',4096,()=>console.log('ready'))
