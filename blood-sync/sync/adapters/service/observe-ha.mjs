// Read-only observer for a pre-provisioned drill. Does not promote or fence nodes.
import pg from 'pg'
import {readFileSync} from 'node:fs'
import {pathToFileURL} from 'node:url'
import {setTimeout as delay} from 'node:timers/promises'

export async function inspect(config){
  const c=new pg.Client({...config,connectionTimeoutMillis:3000,query_timeout:3000,
    options:'-c default_transaction_read_only=on -c statement_timeout=2500'})
  c.on('error',()=>{})
  try{
    await c.connect()
    const {rows}=await c.query(`select generation, term::text,
      pg_is_in_recovery() as standby,
      current_setting('fsync')='on' and current_setting('synchronous_standby_names')='standby'
        and exists(select from pg_stat_replication where application_name='standby'
        and state='streaming' and sync_state='sync') as replicated
      from sync_authority where id=1`)
    if(rows.length!==1)throw Error('missing authority')
    return rows[0]
  }finally{await c.end().catch(()=>{})}
}
export function classify(rows,generation){
  const visible=rows.filter(Boolean)
  const primaries=visible.filter(r=>!r.standby)
  const eligible=primaries.filter(r=>r.replicated)
  return {visible:visible.length,primaries:primaries.length,eligible:eligible.length,
    term:eligible.length===1?eligible[0].term:null,
    status:visible.some(r=>r.generation!==generation)?'wrong-generation':
      primaries.length>1?'multiple-primaries':visible.length!==rows.length?'incomplete':
      eligible.length===1?'single-candidate':'unavailable'}
}
if(process.argv[1]&&pathToFileURL(process.argv[1]).href===import.meta.url){
  const {nodes,generation,samples=60}=JSON.parse(readFileSync(process.argv[2]))
  if(!Array.isArray(nodes)||nodes.length<2||new Set(nodes.map(n=>n.host)).size!==nodes.length||
     !Number.isInteger(samples)||samples<1||samples>3600||!generation)throw Error('expected distinct database hosts, generation and 1..3600 samples')
  const configs=nodes.map(({host,port=5432,database,user,caFile,passwordFile})=>{
    if(!host||host.includes('/')||!caFile||!user||!database)throw Error('expected TLS database settings')
    return {host,port,database,user,password:readFileSync(passwordFile,'utf8').trim(),
      ssl:{rejectUnauthorized:true,ca:readFileSync(caFile,'utf8')}}
  })
  let last=0n
  for(let i=0;i<samples;i++){
    const rows=await Promise.all(configs.map(c=>inspect(c).catch(()=>null)))
    const observation=classify(rows,generation)
    if(observation.status!=='single-candidate'||(observation.term&&BigInt(observation.term)<last))process.exitCode=1
    if(observation.term&&BigInt(observation.term)>last)last=BigInt(observation.term)
    console.log(JSON.stringify({at:Date.now(),rows,observation}))
    if(i+1<samples)await delay(1000)
  }
}
