export const packages=['rxdb@17.8.0','rxjs@7','ws@8']
export const perProcess=14
const schema={version:0,primaryKey:'id',type:'object',properties:{id:{type:'string',maxLength:60},text:{type:'string'}},required:['id','text']}
export async function database(name,rooms){
  const {createRxDatabase}=await import('rxdb/plugins/core'),{getRxStorageMemory}=await import('rxdb/plugins/storage-memory')
  const db=await createRxDatabase({name,storage:getRxStorageMemory(),multiInstance:false,eventReduce:true})
  await db.addCollections(Object.fromEntries(rooms.map(r=>[r,{schema}])));return db
}
export async function start(c){
  const port=c.freePort(),rooms=Array.from({length:c.rooms},(_,i)=>'room'+i)
  await c.spawn('node',['--input-type=module','-e',`import {database} from './rxdb.mjs';import {startWebsocketServer} from 'rxdb/plugins/replication-websocket'
    await startWebsocketServer({database:await database('server',${JSON.stringify(rooms)}),port:${port},hostname:'127.0.0.1',path:'/'})`])
  await c.listening(port);return {port}
}
export async function open({port},room,me,seen){
  const {replicateWithWebsocketServer}=await import('rxdb/plugins/replication-websocket')
  const db=await database('db'+me,[room]),edits=db[room]
  edits.insert$.subscribe(e=>seen(e.documentData.text))
  const link=await replicateWithWebsocketServer({collection:edits,url:`ws://127.0.0.1:${port}/`,live:true})
  await link.awaitInitialReplication();return {edit:(id,text)=>edits.insert({id,text})}
}
