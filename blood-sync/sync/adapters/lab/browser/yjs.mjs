import {createServer} from 'node:http'
import {readFileSync} from 'node:fs'
import {createRequire} from 'node:module'
import {spawn} from 'node:child_process'
import {once} from 'node:events'
import {createServer as tcp} from 'node:net'
import {setTimeout as sleep} from 'node:timers/promises'
const lab=new URL('../',import.meta.url).pathname,R=new URL('../../../../',import.meta.url).pathname,L=process.env.HOME+'/.cache/blood-async/browser/'
const load=createRequire(R+'pixelroom/'),{chromium}=load('playwright-core'),{WebSocket,WebSocketServer}=load('ws')
const [label,edits='100',gap='250',persist='0']=process.argv.slice(2)
const script=`import {Y,HocuspocusProvider,HocuspocusProviderWebsocket,IndexeddbPersistence} from '/sdk.js'
const real=WebSocket.prototype.send
window.pushes=[];window.armed=false
WebSocket.prototype.send=function(d){if(window.armed){window.armed=false;window.pushes.push(performance.now())}return real.call(this,d)}
const Real=WebSocket
window.lastFrame=0
window.WebSocket=class extends Real{constructor(...a){super(...a);this.addEventListener('message',e=>{if(typeof e.data!=='string')window.lastFrame=performance.now()})}}
window.open_=async(path,room,persist)=>{
  const seen=window.seen={},lag=window.lag={}
  const document=new Y.Doc(),list=window.list=document.getArray('edits')
  list.observe(e=>e.changes.delta.forEach(d=>d.insert?.forEach(v=>{const t=performance.now();if(!(v in seen)){seen[v]=performance.timeOrigin+t;lag[v]=t-window.lastFrame}})))
  if(persist){const store=window.store=new IndexeddbPersistence(room,document);await store.whenSynced}
  const websocketProvider=new HocuspocusProviderWebsocket({url:'ws://'+location.host+path,WebSocketPolyfill:window.WebSocket})
  await new Promise(ok=>{const p=window.provider=new HocuspocusProvider({websocketProvider,name:room,document,token:'t',onSynced:()=>ok()});p.attach?.()})
  window.synced=true
}
window.edit=async text=>{
  const n=window.pushes.length,t0=performance.now(),abs=performance.timeOrigin+t0
  window.armed=true
  window.list.push([text])
  const resolved=performance.now()-t0
  for(let i=0;i<2000&&window.pushes.length===n;i++)await new Promise(r=>setTimeout(r,1))
  return {abs,resolved,pushed:window.pushes[n]-t0}
}
window.ready=true`
const free=()=>new Promise(ok=>{const s=tcp().listen(0,'127.0.0.1',()=>{const p=s.address().port;s.close(()=>ok(p))})})
const backend=await free()
const server=spawn('taskset',['-c',process.env.SERVER_CPUS??'2,3',process.execPath,'--input-type=module','-e',
  `import {Server} from '@hocuspocus/server';await new Server({port:${backend},address:'127.0.0.1',quiet:true}).listen()`],
  {detached:true,cwd:L,stdio:['pipe','ignore','ignore']})
for(let i=0;i<200;i++){const ok=await new Promise(r=>{const s=new WebSocket('ws://127.0.0.1:'+backend);s.on('open',()=>{s.terminate();r(true)});s.on('error',()=>r(false))});if(ok)break;await sleep(50)}
const files={'/':['text/html','<script type=module src=/page.js></script>'],'/page.js':['text/javascript',script],'/sdk.js':['text/javascript',readFileSync(L+'yjs-bundle.js')]}
const site=createServer((req,res)=>{const f=files[req.url];res.writeHead(f?200:404,{'content-type':f?.[0]??'text/plain'});res.end(f?.[1])})
const peers=new WebSocketServer({noServer:true}),sockets=new Set()
site.on('upgrade',(req,socket,head)=>{
  socket.setNoDelay(true)
  peers.handleUpgrade(req,socket,head,client=>{
    const up=new WebSocket(`ws://127.0.0.1:${backend}/`,{perMessageDeflate:false})
    sockets.add(client);client.on('close',()=>{sockets.delete(client);up.terminate()})
    for(const s of [client,up])s.on('error',()=>{})
    up.on('open',()=>up._socket.setNoDelay(true))
    up.on('close',code=>client.close(code===1006?1011:code===1005?1000:code))
    const early=[];client.on('message',(d,b)=>up.readyState===1?up.send(d,{binary:b}):early.push([d,b]));up.on('open',()=>{for(const [d,b] of early)up.send(d,{binary:b})})
    up.on('message',(d,b)=>client.send(d,{binary:b}))
  })
})
site.listen(0,'127.0.0.1');await once(site,'listening');const port=site.address().port
const browser=await chromium.launch({executablePath:process.env.CHROMIUM??'/usr/bin/chromium',args:['--no-sandbox']})
try{
  const person=async who=>{
    const context=await browser.newContext(),page=await context.newPage()
    await page.goto('http://127.0.0.1:'+port+'/');await page.waitForFunction(()=>window.ready)
    await page.evaluate(([p,r,s])=>{window.open_(p,r,s)},['/'+who,'r0',persist==='1'])
    await page.waitForFunction(()=>window.synced,null,{timeout:20000})
    return page
  }
  const author=await person('p0'),reader=await person('p1'),third=await person('p2')
  for(let i=0;i<10;i++){await author.evaluate(t=>window.edit(t),'warm'+i);await sleep(+gap)}
  const sent=[]
  for(let i=0;i<+edits;i++){sent.push(await author.evaluate(t=>window.edit(t),'t'+i));await sleep(+gap+Math.random()*20)}
  await sleep(500)
  const seen=await reader.evaluate(()=>window.seen),lag=await reader.evaluate(()=>window.lag),seen3=await third.evaluate(()=>window.seen)
  const q=(v,p)=>{const s=v.filter(x=>Number.isFinite(x)).sort((a,b)=>a-b);return s.length?Math.round(s[Math.min(s.length-1,Math.floor(s.length*p))]*100)/100:null}
  const screen=sent.map((s,i)=>seen['t'+i]-s.abs),pushed=sent.map(s=>s.pushed),resolved=sent.map(s=>s.resolved),inPage=sent.map((s,i)=>lag['t'+i])
  console.log(JSON.stringify({at:new Date().toISOString(),label,bundle:'yjs-bundle.js',persist:persist==='1',edits:+edits,gap:+gap,missing:screen.filter(x=>!Number.isFinite(x)).length,missingThird:sent.filter((s,i)=>!(('t'+i) in seen3)).length,
    screen50:q(screen,.5),screen95:q(screen,.95),screenMin:q(screen,0),pushed50:q(pushed,.5),pushed95:q(pushed,.95),resolved50:q(resolved,.5),resolved95:q(resolved,.95),
    readerFrameToScreen50:q(inPage,.5),readerFrameToScreen95:q(inPage,.95)}))
}finally{
  await browser.close();for(const s of sockets)s.terminate();site.close();site.closeAllConnections()
  try{process.kill(-server.pid,'SIGKILL')}catch{}
}
