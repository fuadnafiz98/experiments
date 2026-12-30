export const packages=['ws@8','fake-indexeddb@6']
export const confirms=true
const project=process.env.HOME+'/Developer/experiments/blood-sync/'
export async function start(c){
  const lab=project+'sync/adapters/lab/',stock=process.env.STOCK==='1'
  const args=stock?[lab+'systems/stock-serve.mjs']:[lab+'edge/heavy-serve.mjs',process.env.FANOUT]
  const server=await c.spawn('node',args,{CROWD:c.rooms+'x'+c.per,LIVE_MS:'40',...stock?{}:{BEHIND_PROXY:'1'}})
  while(!server.lines.length)await c.pause(50)
  const {port,tokens,certificate}=JSON.parse(server.lines[0])
  return {port,tokens,certificate,per:c.per,stock,early:process.env.EARLY==='1'}
}
let ready
function browser(info){
  return ready??=(async()=>{
    const {WebSocket}=await import('ws');await import('fake-indexeddb/auto')
    const scheme=info.stock?'wss':'ws'
    globalThis.window=globalThis;globalThis.location={href:`${scheme.replace('ws','http')}://127.0.0.1:${info.port}/`,origin:`${scheme.replace('ws','http')}://127.0.0.1:${info.port}`,protocol:scheme.replace('ws','http')+':',host:'127.0.0.1:'+info.port}
    Object.defineProperty(globalThis,'navigator',{value:{onLine:true},configurable:true})
    globalThis.addEventListener??=()=>{};globalThis.removeEventListener??=()=>{};globalThis.reportError??=e=>{throw e}
    globalThis.WebSocket=class extends WebSocket{
      constructor(url){
        const at=new URL(url),[,i,room]=at.pathname.split('/').map(p=>p.replace('p',''));at.pathname=info.stock?'/v1/'+room:'/live'
        super(at,{perMessageDeflate:false,ca:info.certificate,headers:{authorization:'Bearer '+info.tokens.slice(+i*43,+i*43+43)}})
      }
    }
    return import(process.env.SDK??project+'browser/dist/index.js')
  })()
}
export async function open(info,name,me,seen){
  const {createReplica}=await browser(info),i=+me.slice(1),room='r'+Math.floor(i/info.per)
  const replica=createReplica({endpoint:`${info.stock?'wss':'ws'}://127.0.0.1:${info.port}/p${i}`,room,key:me,early:info.early,initial:[],reduce:(list,text)=>[...list,text]})
  let waiting=[]
  await new Promise((ok,no)=>{
    replica.subscribe(()=>{
      const {value,status,pending}=replica.getSnapshot()
      if(status==='synced')ok()
      if(['error','denied','resync'].includes(status))no(Error(status))
      for(const text of value.slice(-40))seen(text)
      if(!pending){for(const f of waiting)f();waiting=[]}
    })
    replica.start()
  })
  return {async edit(id,text){await replica.send(text);if(replica.getSnapshot().pending)await new Promise(ok=>waiting.push(ok))}}
}
