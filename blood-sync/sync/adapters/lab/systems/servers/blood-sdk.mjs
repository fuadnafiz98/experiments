export const packages=['ws@8','fake-indexeddb@6']
export const confirms=true
const project=process.env.HOME+'/Developer/experiments/blood-sync/'
export async function start(c){
  const lab=project+'sync/adapters/lab/',stock=process.env.STOCK==='1'
  if(process.env.NOSAVE==='1'){
    const {writeFileSync,readFileSync}=await import('node:fs'),{createHash,randomBytes}=await import('node:crypto'),{execFileSync}=await import('node:child_process')
    const secure=process.env.TLS==='1',tokens=Array.from({length:c.people},()=>randomBytes(32).toString('base64url'))
    execFileSync('openssl',['req','-x509','-newkey','ec','-pkeyopt','ec_paramgen_curve:prime256v1','-nodes','-days','1','-subj','/CN=localhost','-addext','subjectAltName=IP:127.0.0.1','-keyout',c.dir+'/key','-out',c.dir+'/cert'],{stdio:'ignore'})
    writeFileSync(c.dir+'/access',tokens.map((t,i)=>[createHash('sha256').update(t).digest('hex'),'one','u'+i,'phone','r'+Math.floor(i/c.per),Date.now()+86400000,'write'].join(' ')).join('\n'))
    const server=await c.spawn(process.env.FANOUT,[c.dir+'/cert',c.dir+'/key','0'],{NO_SAVE:c.dir+'/access',...secure?{}:{BEHIND_PROXY:'1'}})
    while(!server.lines.length)await c.pause(50)
    return {port:JSON.parse(server.lines[0]).port,tokens:tokens.join(''),certificate:readFileSync(c.dir+'/cert','utf8'),per:c.per,secure,early:true}
  }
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
    const scheme=info.stock||info.secure?'wss':'ws'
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
  const replica=createReplica({endpoint:`${info.stock||info.secure?'wss':'ws'}://127.0.0.1:${info.port}/p${i}`,room,key:me,early:info.early,initial:[],reduce:(list,text)=>[...list,text]})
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
