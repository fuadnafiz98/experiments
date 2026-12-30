export const packages=['@rocicorp/zero@1.14.0','pg@8.23.1']
export async function start(c){
  const port=c.freePort(),net=await c.network()
  const db=await c.docker('postgres:17-alpine',{label:'db',args:['--network',net],env:{POSTGRES_PASSWORD:'lab',POSTGRES_DB:'lab'},command:['-c','wal_level=logical']})
  for(let i=0;;i++){try{await db.exec('psql','-h','127.0.0.1','-U','postgres','-d','lab','-v','ON_ERROR_STOP=1','-c','create table edits(id text primary key,room text not null,text text not null);create index on edits(room)');break}catch(e){if(i>100)throw e;await c.pause(300)}}
  const upstream=`postgresql://postgres:lab@${db.name}:5432/lab`
  const api=await c.docker('rocicorp/zero:1.14.0',{label:'api',args:['--network',net,'-v',c.home+':/app:ro'],env:{ZERO_UPSTREAM_DB:upstream,NODE_ENV:'production'},command:['exec node /app/zero/api.mjs']})
  const cache=await c.docker('rocicorp/zero:1.14.0',{label:'cache',args:['--network',net],ports:{[port]:4848},env:{NODE_ENV:'production',ZERO_UPSTREAM_DB:upstream,ZERO_REPLICA_FILE:'/tmp/zero.db',ZERO_ADMIN_PASSWORD:'lab',ZERO_QUERY_URL:`http://${api.name}:3000/query`,ZERO_MUTATE_URL:`http://${api.name}:3000/mutate`,ZERO_ENABLE_TELEMETRY:'false',DO_NOT_TRACK:'1'}})
  await c.answers(`http://127.0.0.1:${port}/keepalive`).catch(async e=>{throw Error(e.message+'\n'+await cache.log())})
  return {port}
}
export async function open({port},room,me,seen){
  const {Zero}=await import('@rocicorp/zero'),{schema,queries,mutators}=await import('./zero/schema.mjs')
  const zero=new Zero({cacheURL:`http://127.0.0.1:${port}`,schema,mutators,userID:me,auth:me,kvStore:'mem',logLevel:'error'})
  const had=new Set()
  await new Promise(ok=>zero.materialize(queries.room(room)).addListener((rows,type)=>{
    for(const row of rows)if(!had.has(row.id)){had.add(row.id);seen(row.text)}
    if(type==='complete')ok()
  }))
  return {edit:async(id,text)=>{
    const result=await zero.mutate(mutators.edit({id,room,text})).server
    if(result.type==='error')throw Error(result.error.message)
  }}
}
