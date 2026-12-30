export const packages=['tinybase@10.1.0','ws@8']
export async function start(c){
  const port=c.freePort()
  await c.spawn('node',['--input-type=module','-e',`import {createWsServer} from 'tinybase/synchronizers/synchronizer-ws-server';import {WebSocketServer} from 'ws';createWsServer(new WebSocketServer({port:${port},host:'127.0.0.1'}))`])
  await c.listening(port);return {port}
}
export async function open({port},room,me,seen){
  const {createMergeableStore}=await import('tinybase'),{createWsSynchronizer}=await import('tinybase/synchronizers/synchronizer-ws-client'),{WebSocket}=await import('ws')
  const store=createMergeableStore(me)
  store.addRowListener('edits',null,(s,t,row)=>seen(s.getCell(t,row,'text')))
  const link=await createWsSynchronizer(store,new WebSocket(`ws://127.0.0.1:${port}/${room}`));await link.startSync()
  return {edit:(id,text)=>{store.setRow('edits',id,{text})}}
}
