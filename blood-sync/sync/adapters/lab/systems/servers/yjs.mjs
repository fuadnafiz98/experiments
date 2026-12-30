export const packages=['@hocuspocus/server@4.11.0','@hocuspocus/provider@4.11.0','yjs@13.6.33','ws@8']
export async function start(c){
  const port=c.freePort()
  await c.spawn('node',['--input-type=module','-e',`import {Server} from '@hocuspocus/server';await new Server({port:${port},address:'127.0.0.1',quiet:true}).listen()`])
  await c.listening(port);return {port}
}
export async function open({port},room,me,seen){
  const {HocuspocusProvider,HocuspocusProviderWebsocket}=await import('@hocuspocus/provider'),Y=await import('yjs'),{WebSocket}=await import('ws')
  const document=new Y.Doc(),list=document.getArray('edits')
  list.observe(e=>e.changes.delta.forEach(d=>d.insert?.forEach(seen)))
  const websocketProvider=new HocuspocusProviderWebsocket({url:`ws://127.0.0.1:${port}`,WebSocketPolyfill:WebSocket})
  await new Promise(ok=>{const p=new HocuspocusProvider({websocketProvider,name:room,document,token:'t',onSynced:()=>ok()});p.attach?.()})
  return {edit:(id,text)=>list.push([text])}
}
