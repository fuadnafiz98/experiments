import {createRequire} from 'node:module'
const uws=createRequire(import.meta.url)('uWebSockets.js'),secure=process.argv[3],app=secure?uws.SSLApp({key_file_name:secure+'/key',cert_file_name:secure+'/cert'}):uws.App()
app.ws('/*',{maxPayloadLength:1<<20,maxBackpressure:1<<24,idleTimeout:0,compression:uws.DISABLED,
  upgrade(res,req,context){res.upgrade({room:req.getUrl()},req.getHeader('sec-websocket-key'),req.getHeader('sec-websocket-protocol'),req.getHeader('sec-websocket-extensions'),context)},
  open(ws){ws.subscribe(ws.getUserData().room)},message(ws,data,binary){app.publish(ws.getUserData().room,data,binary)}})
app.listen('127.0.0.1',+process.argv[2],ok=>console.log(ok?'ready':'failed'))
