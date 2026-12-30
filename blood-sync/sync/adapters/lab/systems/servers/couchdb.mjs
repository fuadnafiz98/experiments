export const packages=['pouchdb-core@9','pouchdb-adapter-memory@9','pouchdb-adapter-http@9','pouchdb-replication@9']
export async function start(c){
  const port=c.freePort(),base=`http://127.0.0.1:${port}`,headers={authorization:'Basic '+Buffer.from('lab:lab').toString('base64')}
  await c.docker('couchdb:3',{ports:{[port]:5984},env:{COUCHDB_USER:'lab',COUCHDB_PASSWORD:'lab'}})
  await c.answers(base+'/_up')
  for(const db of ['_users','_replicator',...Array.from({length:c.rooms},(_,i)=>'room'+i)]){
    const r=await fetch(base+'/'+db,{method:'PUT',headers});if(!r.ok&&r.status!==412)throw Error(db+' '+await r.text())
  }
  return {port}
}
let ready
async function prepare(){
  const load=async n=>(await import(n)).default,PouchDB=await load('pouchdb-core')
  for(const part of ['pouchdb-adapter-memory','pouchdb-adapter-http','pouchdb-replication'])PouchDB.plugin(await load(part))
  return PouchDB
}
export async function open({port},room,me,seen){
  const PouchDB=await (ready??=prepare())
  const local=new PouchDB(room+me,{adapter:'memory'}),remote=new PouchDB(`http://127.0.0.1:${port}/${room}`,{auth:{username:'lab',password:'lab'},skip_setup:true})
  local.setMaxListeners(50);remote.setMaxListeners(50)
  local.changes({live:true,since:'now',include_docs:true}).on('change',c=>seen(c.doc.text))
  await local.replicate.from(remote);local.sync(remote,{live:true,retry:true})
  return {edit:(id,text)=>local.put({_id:id,text})}
}
