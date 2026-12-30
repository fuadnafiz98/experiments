export const packages=['@instantdb/core@1.0.67']
const version='15358ad712df6879b8953ee8289af0e891d4dde8'
export async function start(c){
  const port=c.freePort(),base=`http://127.0.0.1:${port}`,net=await c.network()
  const settings=['wal_level=logical','max_replication_slots=10','max_wal_senders=10','shared_preload_libraries=pg_hint_plan','random_page_cost=1.1']
  const db=await c.docker('ghcr.io/instantdb/postgresql@sha256:45916a14c2312decb54881a054b346f3a088c5a0ade13089716c970da70572a5',{label:'pg',args:['--network',net,'--shm-size','256m'],env:{POSTGRES_USER:'instant',POSTGRES_PASSWORD:'lab',POSTGRES_DB:'instant'},command:['postgres',...settings.flatMap(s=>['-c',s])]})
  for(let i=0;;i++){try{await db.exec('pg_isready','-h','127.0.0.1','-U','instant');break}catch(e){if(i>240)throw e;await c.pause(250)}}
  const server=await c.docker('ghcr.io/instantdb/server:'+version,{label:'server',args:['--network',net],ports:{[port]:8888},env:{WAL_HISTORY_STORAGE:'pg',DATABASE_URL:`postgresql://instant:lab@${db.name}:5432/instant?sslmode=disable`,CONNECTION_POOL_SIZE:'20',INSTANT_BACKEND_URL:base,INSTANT_DASHBOARD_URL:base,JAVA_OPTS:'-Xmx2g'}})
  try{await c.answers(base+'/health/system',{},110000)}catch(e){throw Error(e.message+'\n'+(await server.log()).slice(-2500))}
  const attr=indexed=>({valueType:'string',required:true,isIndexed:indexed,config:{indexed,unique:false},metadata:{}})
  const schema={entities:{edits:{attrs:{key:attr(false),room:attr(true),text:attr(false)},links:{}}},links:{},rooms:{}}
  const r=await fetch(base+'/dash/apps/ephemeral',{method:'POST',headers:{'content-type':'application/json'},body:JSON.stringify({title:'lab',schema})}),answer=await r.json()
  if(!r.ok)throw Error('app '+JSON.stringify(answer).slice(0,1500))
  return {port,appId:answer.app.id}
}
class Memory{
  map=new Map()
  async getItem(k){return this.map.get(k)??null}
  async setItem(k,v){this.map.set(k,v)}
  async removeItem(k){this.map.delete(k)}
  async multiSet(pairs){for(const [k,v] of pairs)this.map.set(k,v)}
  async getAllKeys(){return [...this.map.keys()]}
}
class Online{
  static async getIsOnline(){return true}
  static listen(){return ()=>{}}
}
export async function open({port,appId},room,me,seen){
  globalThis.window??=globalThis
  const {init,id}=await import('@instantdb/core')
  const db=init({appId,apiURI:`http://127.0.0.1:${port}`,websocketURI:`ws://127.0.0.1:${port}/runtime/session`,devtool:false,__extraDedupeKey:me},Memory,Online)
  await new Promise((ok,no)=>db.subscribeQuery({edits:{$:{where:{room}}}},({error,data})=>{if(error)return no(Error(error.message));data.edits.forEach(r=>seen(r.text));ok()}))
  return {edit:(key,text)=>db.transact(db.tx.edits[id()].update({key,room,text}))}
}
