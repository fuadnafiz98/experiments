export const packages=['@automerge/automerge-repo-sync-server@0.3.0','@automerge/automerge-repo@2','@automerge/automerge-repo-network-websocket@2']
async function connect(port){
  const {Repo}=await import('@automerge/automerge-repo'),{WebSocketClientAdapter}=await import('@automerge/automerge-repo-network-websocket')
  return new Repo({network:[new WebSocketClientAdapter(`ws://127.0.0.1:${port}`)]})
}
export async function start(c){
  const port=c.freePort(),{readFileSync}=await import('node:fs'),at='node_modules/@automerge/automerge-repo-sync-server/',bin=JSON.parse(readFileSync(c.home+'/'+at+'package.json')).bin
  await c.spawn('node',[at+(typeof bin==='string'?bin:Object.values(bin)[0])],{PORT:String(port),DATA_DIR:c.dir+'/data'})
  await c.listening(port)
  const repo=await connect(port);await repo.networkSubsystem.whenReady?.()
  const docs=Array.from({length:c.rooms},()=>repo.create({edits:{}}).url);await c.pause(2000)
  return {port,docs}
}
export async function open({port,docs},room,me,seen){
  const repo=await connect(port),handle=await repo.find(docs[+room.slice(4)])
  handle.on('change',({doc,patches})=>{for(const id of new Set(patches.filter(p=>p.path[0]==='edits'&&p.path[1]).map(p=>p.path[1])))seen(doc.edits[id])})
  return {edit:(id,text)=>handle.change(d=>{d.edits[id]=text})}
}
