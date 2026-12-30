import {readFileSync,writeFileSync} from 'node:fs'
import * as Y from 'yjs'
import * as enc from 'lib0/encoding'
import {WebSocket} from 'ws'
const [name,out,port,conns,per,each,bytes]=process.argv.slice(2).map((v,i)=>i>1?+v:v)
const parts=[],u32=n=>{const b=Buffer.alloc(4);b.writeUInt32LE(n);return b},blob=b=>{b=Buffer.from(b);parts.push(u32(b.length),b)}
const MARK='@@T'+'0'.repeat(18),filler=n=>Array.from({length:n},(_,i)=>'abcdefghijklmnopqrstuvwxyz ,.'[(i*7+n)%29]).join('')
const body=MARK+filler(bytes-MARK.length)
let info=null,hellos=[]
if(name.startsWith('blood'))info=JSON.parse(readFileSync(process.env.INFO))
const served=name==='blood'||name==='blood-nosave'
if(served){
  const rooms=conns/per
  for(let from=0;from<rooms;from+=50)await Promise.all(Array.from({length:Math.min(50,rooms-from)},async(_,k)=>{
    const room=from+k,ws=new WebSocket(`${process.env.TLS?'wss':'ws'}://${process.env.REMOTE??'127.0.0.1'}:${port}/live`,{rejectUnauthorized:false,headers:{Authorization:'Bearer '+info.tokens.slice(room*per*43,room*per*43+43)}})
    hellos[room]=await new Promise((ok,no)=>{ws.on('message',(d,b)=>{if(!b)ok(JSON.parse(d))});ws.on('error',no)});ws.close()
  }))
}
if(name==='y-sweet')for(let from=0;from<conns/per;from+=20)await Promise.all(Array.from({length:Math.min(20,conns/per-from)},async(_,k)=>{
  const a=await fetch(`http://127.0.0.1:${port}/doc/new`,{method:'POST',headers:{'content-type':'application/json'},body:JSON.stringify({docId:'r'+(from+k)})})
  if(!a.ok)throw Error('doc '+a.status);await a.text()
}))
const yjs=['y-websocket','y-sweet','hocuspocus'].includes(name)
parts.push(u32(conns),u32(each))
for(let i=0;i<conns;i++){
  const room=Math.floor(i/per),r='r'+room,frames=[],init=[]
  let path='/'+r,header=''
  if(name.startsWith('blood')){path='/live';header='Authorization: Bearer '+info.tokens.slice(i*43,i*43+43)+'\r\n'}
  if(name==='centrifugo'){path='/connection/websocket';init.push([1,'{"id":1,"connect":{}}'],[1,`{"id":2,"subscribe":{"channel":"${r}"}}`])}
  if(name==='socket.io'){path='/socket.io/?EIO=4&transport=websocket&room='+r;init.push([1,'40'])}
  if(served&&hellos[room].early)init.push([1,JSON.stringify({v:1,room:hellos[room].room,g:hellos[room].g,op:'early'})])
  if(name==='y-sweet')path=`/d/${r}/ws/${r}`
  const wrap=write=>{const e=enc.createEncoder();if(name==='hocuspocus')enc.writeVarString(e,r);write(e);return enc.toUint8Array(e)}
  if(yjs){
    if(name==='hocuspocus')init.push([2,wrap(e=>{enc.writeVarUint(e,2);enc.writeVarUint(e,0);enc.writeVarString(e,'t')})])
    init.push([2,wrap(e=>{enc.writeVarUint(e,0);enc.writeVarUint(e,0);enc.writeVarUint8Array(e,Y.encodeStateVector(new Y.Doc()))})])
    const doc=new Y.Doc(),text=doc.getText('t');let update;doc.on('update',u=>{update=u})
    for(let k=0;k<each;k++){text.insert(text.length,body);const u=update;frames.push([2,wrap(e=>{enc.writeVarUint(e,0);enc.writeVarUint(e,2);enc.writeVarUint8Array(e,u)})])}
  }else for(let k=0;k<each;k++){
    if(name==='uwebsockets'||name==='blood-live')frames.push([2,body])
    if(name==='socket.io')frames.push([1,'42'+JSON.stringify(['edit',body])])
    if(name==='centrifugo')frames.push([1,JSON.stringify({id:3+k,publish:{channel:r,data:{t:body}}})])
    if(served)frames.push([1,JSON.stringify({v:1,room:hellos[room].room,g:hellos[room].g,op:'push',id:'e'+k+'x'+i,data:Buffer.from(body).toString('base64')})])
  }
  parts.push(u32(room),u32(name==='blood-nosave'?per-1:per));blob(path);blob(header);parts.push(u32(init.length));for(const [op,b] of init){parts.push(u32(op));blob(b)}
  for(const [op,b] of frames){
    const raw=Buffer.from(b),coded=served,at=raw.indexOf(coded?Buffer.from(MARK).toString('base64'):MARK)
    if(at<0)throw Error('no marker');parts.push(u32(op),u32(at),u32(coded?1:0));blob(raw)
  }
}
writeFileSync(out,Buffer.concat(parts));process.exit(0)
