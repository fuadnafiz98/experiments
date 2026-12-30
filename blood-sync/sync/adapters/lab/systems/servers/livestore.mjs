export const packages=['@livestore/livestore@0.5.1','@livestore/adapter-node@0.5.1','@livestore/sync-cf@0.5.1','effect@4.1.4','@effect/platform-node@4.1.4','@effect/platform-node-shared@4.1.4','@effect/platform-browser@4.1.4','@effect/platform-bun@4.1.4','@effect/opentelemetry@4.1.4','@effect/vitest@4.1.4','@opentelemetry/api@1','@opentelemetry/resources@2','@standard-schema/spec@1','miniflare@4.20260730.0','esbuild@0.28.2']
export async function start(c){
  const port=c.freePort(),{createRequire}=await import('node:module')
  const {build}=createRequire(c.home+'/')('esbuild')
  await build({entryPoints:[c.home+'/livestore/worker.js'],bundle:true,format:'esm',platform:'neutral',mainFields:['module','main'],conditions:['workerd','worker','browser'],external:['cloudflare:*','node:*'],outfile:c.dir+'/worker.js',logLevel:'error'})
  await c.spawn('node',['--input-type=module','-e',`import {Miniflare} from 'miniflare'
    await new Miniflare({host:'127.0.0.1',port:${port},modules:true,scriptPath:process.env.TMPDIR+'/worker.js',modulesRoot:process.env.TMPDIR,compatibilityDate:'2026-05-01',compatibilityFlags:['nodejs_compat','enable_request_signal'],
      durableObjects:{SYNC_BACKEND_DO:{className:'SyncBackendDO',useSQLite:true}},durableObjectsPersist:process.env.TMPDIR+'/objects'}).ready`],{MINIFLARE_TELEMETRY_DISABLED:'1',WRANGLER_SEND_METRICS:'false'})
  await c.listening(port)
  return {port,run:process.pid+'-'+Date.now()}
}
export async function open({port,run},room,me,seen){
  const {createStorePromise,makeSchema,Schema,State,Events,queryDb}=await import('@livestore/livestore')
  const {makeAdapter}=await import('@livestore/adapter-node'),{makeWsSync}=await import('@livestore/sync-cf/client')
  const edits=State.SQLite.table({name:'edits',columns:{id:State.SQLite.text({primaryKey:true}),room:State.SQLite.text(),text:State.SQLite.text()}})
  const events={edit:Events.synced({name:'v1.Edit',schema:Schema.Struct({id:Schema.String,room:Schema.String,text:Schema.String})})}
  const materializers=State.SQLite.materializers(events,{'v1.Edit':row=>edits.insert(row)})
  const schema=makeSchema({events,state:State.SQLite.makeState({tables:{edits},materializers})})
  const adapter=makeAdapter({storage:{type:'in-memory'},clientId:me,sync:{backend:makeWsSync({url:`ws://127.0.0.1:${port}`}),initialSyncOptions:{_tag:'Blocking',timeout:30000}}})
  const store=await createStorePromise({adapter,schema,storeId:room+'-'+run,disableDevtools:true})
  store.subscribe(queryDb(edits),rows=>rows.forEach(r=>seen(r.text)))
  return {edit:(id,text)=>store.commit(events.edit({id,room,text}))}
}
