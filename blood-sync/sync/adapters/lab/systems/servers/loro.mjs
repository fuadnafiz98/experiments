export const packages=['loro-crdt@1.21.3','loro-websocket@0.6.2','loro-adaptors@0.6.1','loro-protocol@0.3.0','@loro-dev/flock@4.5.2','ws@8']
export async function start(c){
  const port=c.freePort()
  await c.spawn('node',['--input-type=module','-e',`import {SimpleServer} from 'loro-websocket/server';import {mkdir,readFile,writeFile,rename} from 'node:fs/promises'
    const dir=process.env.TMPDIR+'/loro',file=(r,t)=>dir+'/'+encodeURIComponent(r)+'.'+t;await mkdir(dir,{recursive:true})
    await new SimpleServer({port:${port},host:'127.0.0.1',
      onLoadDocument:(r,t)=>readFile(file(r,t)).catch(()=>null),
      onSaveDocument:async(r,t,data)=>{await writeFile(file(r,t)+'.tmp',data);await rename(file(r,t)+'.tmp',file(r,t))}}).start()`])
  await c.listening(port);return {port}
}
export async function open({port},room,me,seen){
  const {WebSocket}=await import('ws');globalThis.WebSocket=WebSocket
  const {LoroWebsocketClient}=await import('loro-websocket'),{LoroAdaptor}=await import('loro-adaptors/loro')
  const client=new LoroWebsocketClient({url:`ws://127.0.0.1:${port}`}),adaptor=new LoroAdaptor(),doc=adaptor.getDoc(),edits=doc.getMap('edits')
  doc.subscribe(batch=>batch.events.forEach(e=>e.diff.type==='map'&&Object.values(e.diff.updated).forEach(v=>seen(v?.text))))
  await client.waitConnected()
  const joined=await client.join({roomId:room,crdtAdaptor:adaptor});await joined.waitForReachingServerVersion()
  return {edit:(id,text)=>{edits.set(id,{id,room,text});doc.commit()}}
}
