export const packages=['--legacy-peer-deps','@evolu/common@8.30.0','@evolu/nodejs@4.6.1']
export async function start(c){
  const port=c.freePort()
  await c.docker('evoluhq/relay:4.3.7',{ports:{[port]:4000}})
  await c.answers(`http://127.0.0.1:${port}/health`)
  const {randomBytes}=await import('node:crypto'),{mkdirSync}=await import('node:fs')
  mkdirSync(c.dir+'/evolu')
  return {port,dir:c.dir+'/evolu',secrets:Array.from({length:c.rooms},()=>randomBytes(32).toString('base64'))}
}
function device(common,local,driver,me){
  const lockManager={request:(name,...rest)=>navigator.locks.request(me+' '+name,...rest),query:async()=>{const all=await navigator.locks.query(),mine=list=>list.filter(l=>l.name.startsWith(me+' ')).map(l=>({...l,name:l.name.slice(me.length+1)}));return {held:mine(all.held),pending:mine(all.pending)}}}
  const createBroadcastChannel=name=>common.createBroadcastChannel(me+':'+name)
  const {createMessageChannel,createMessagePort,createWebSocket,createWorker,createSharedWorker}=common
  const worker=()=>{
    const output=common.createConsoleStoreOutput()
    return common.createRun({console:common.createConsole({output,level:'error'}),consoleStoreOutputEntry:output.entry,createBroadcastChannel,createMessageChannel,createMessagePort,createWebSocket,createSqliteDriver:driver,deleteDatabaseFiles:()=>()=>common.ok(),lockManager,randomBytes:common.createRandomBytes()})
  }
  return local.createEvoluDeps({createBroadcastChannel,createMessageChannel,lockManager,reloadApp:()=>{},getDevicePersistence:()=>Promise.resolve('Persisted'),
    createDbWorker:()=>createWorker(self=>void worker()(local.startDbWorker(self))),
    createStoredWorker:()=>createSharedWorker(self=>void worker()(async run=>{await using _=await run.ok(local.initSharedWorker(self));return await run(common.waitForAbort)}))})
}
export async function open({port,dir,secrets},room,me,seen){
  const {installPolyfills}=await import('@evolu/common/polyfills');installPolyfills()
  const common=await import('@evolu/common'),local=await import('@evolu/common/local-first'),{createNodeJsSqliteDriver}=await import('@evolu/nodejs')
  process.chdir(dir)
  const Schema={edit:{id:common.id('Edit'),room:common.NonEmptyString1000,text:common.NonEmptyString1000}}
  const owner=local.createAppOwner(Buffer.from(secrets[+room.slice(4)],'base64'))
  const deps=device(common,local,createNodeJsSqliteDriver,me)
  deps.evoluError.subscribe(()=>console.error(me,deps.evoluError.get()))
  const run=common.createRun(deps)
  const evolu=await run.ok(local.createEvolu(Schema,{appName:common.Name.orThrow('lab-'+me),appOwner:owner,memoryOnly:true,transports:[local.createOwnerWebSocketTransport({url:local.RelayUrl.orThrow(`ws://127.0.0.1:${port}/`),ownerId:owner.id})]}))
  const query=local.createQueryBuilder(Schema)(db=>db.selectFrom('edit').select(['id','text']))
  evolu.subscribeQuery(query)(()=>evolu.getQueryRows(query).forEach(r=>seen(r.text)))
  await evolu.loadQuery(query)
  await new Promise(ok=>{
    const check=()=>{if(local.syncStateToOwnerSyncStatus(deps.syncState.get(),evolu.name,owner.id).type==='Synced'){stop();ok()}}
    const stop=deps.syncState.subscribe(check);check()
  })
  return {edit:(id,text)=>void evolu.upsert('edit',{id:common.createIdFromString(id),room,text})}
}
