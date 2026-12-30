import {createServer} from 'node:http'
import {readFileSync,writeFileSync,mkdtempSync,rmSync} from 'node:fs'
import {createHash,randomBytes} from 'node:crypto'
import {createRequire} from 'node:module'
import {spawn,execFileSync} from 'node:child_process'
import {createInterface} from 'node:readline'
import {once} from 'node:events'
import {setTimeout as sleep} from 'node:timers/promises'
const lab=new URL('../',import.meta.url).pathname,R=new URL('../../../../',import.meta.url).pathname,L=process.env.HOME+'/.cache/blood-async/browser/'
const load=createRequire(R+'pixelroom/'),{chromium}=load('playwright-core'),{WebSocket,WebSocketServer}=load('ws')
const [bundle,label,edits='100',gap='250',prefillKB='0']=process.argv.slice(2)
const script=`import {createReplica} from '/sdk.js'
const real=WebSocket.prototype.send
window.pushes=[]
WebSocket.prototype.send=function(d){if(typeof d==='string'&&d.includes('"op":"push"'))window.pushes.push(performance.now());return real.call(this,d)}
const Real=WebSocket
window.lastFrame=0
window.WebSocket=class extends Real{constructor(...a){super(...a);this.addEventListener('message',e=>{if(typeof e.data!=='string')window.lastFrame=performance.now()})}}
window.open_=(path,room,key,early)=>{
  const seen=window.seen={},lag=window.lag={}
  const r=window.replica=createReplica({endpoint:path,room,key,early,initial:[],reduce:(s,a)=>[...s,a.text]})
  r.subscribe(()=>{const v=r.getSnapshot().value,t=performance.now(),now=performance.timeOrigin+t;for(let i=Math.max(0,v.length-4);i<v.length;i++)if(!(v[i] in seen)){seen[v[i]]=now;lag[v[i]]=t-window.lastFrame}})
  return r.start()
}
window.edit=async text=>{
  const n=window.pushes.length,t0=performance.now(),abs=performance.timeOrigin+t0
  await window.replica.send({text})
  const resolved=performance.now()-t0
  for(let i=0;i<2000&&window.pushes.length===n;i++)await new Promise(r=>setTimeout(r,1))
  return {abs,resolved,pushed:window.pushes[n]-t0}
}
window.ready=true`
const base=mkdtempSync(process.env.HOME+'/.cache/blood-async/browser-')
const nosave=process.env.NOSAVE==='1',tokens=Array.from({length:3},()=>randomBytes(32).toString('base64url'))
if(nosave){
  execFileSync('openssl',['req','-x509','-newkey','ec','-pkeyopt','ec_paramgen_curve:prime256v1','-nodes','-days','1','-subj','/CN=localhost','-keyout',base+'/key','-out',base+'/cert'],{stdio:'ignore'})
  writeFileSync(base+'/access',tokens.map((t,i)=>[createHash('sha256').update(t).digest('hex'),'one','u'+i,'phone','r0',Date.now()+86400000,'write'].join(' ')).join('\n'))
}
const server=spawn('taskset',['-c',process.env.SERVER_CPUS??'2,3',...nosave?[process.env.FANOUT,base+'/cert',base+'/key','0']:[process.execPath,lab+'edge/heavy-serve.mjs',process.env.FANOUT]],
  {detached:true,stdio:['pipe','pipe','ignore'],env:{...process.env,CROWD:'1x3',BEHIND_PROXY:'1',STORE:base+'/store',EARLY:'1',TMPDIR:base,...nosave?{NO_SAVE:base+'/access'}:{}}})
const info={tokens:tokens.join(''),...JSON.parse((await once(createInterface({input:server.stdout}),'line'))[0])}
const files={'/':['text/html','<script type=module src=/page.js></script>'],'/page.js':['text/javascript',script],'/sdk.js':['text/javascript',readFileSync(bundle)]}
const site=createServer((req,res)=>{const f=files[req.url];res.writeHead(f?200:404,{'content-type':f?.[0]??'text/plain'});res.end(f?.[1])})
const peers=new WebSocketServer({noServer:true}),sockets=new Set()
site.on('upgrade',(req,socket,head)=>{
  const i=+req.url.split('/')[1].slice(1)
  socket.setNoDelay(true)
  peers.handleUpgrade(req,socket,head,client=>{
    const up=new WebSocket(`ws://127.0.0.1:${info.port}/live`,{perMessageDeflate:false,headers:{Authorization:'Bearer '+info.tokens.slice(i*43,i*43+43)}})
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
  const person=async(who,early=true)=>{
    const context=await browser.newContext(),page=await context.newPage()
    await page.goto('http://127.0.0.1:'+port+'/');await page.waitForFunction(()=>window.ready)
    await page.evaluate(([p,r,k,e])=>window.open_(p,r,k,e),['/'+who,'r0',who,early])
    for(let i=0;i<1000;i++){if(await page.evaluate(()=>window.replica.getSnapshot().status)==='synced')break;await sleep(10)}
    return page
  }
  const author=await person('p0'),reader=await person('p1'),plain=await person('p2',false)
  for(let i=0;i<Math.ceil(+prefillKB/4);i++){await author.evaluate(t=>window.edit(t),'fill'+i+':'+'x'.repeat(4090));await sleep(+gap)}
  for(let i=0;i<10;i++){await author.evaluate(t=>window.edit(t),'warm'+i);await sleep(+gap)}
  const sent=[]
  for(let i=0;i<+edits;i++){sent.push(await author.evaluate(t=>window.edit(t),'t'+i));await sleep(+gap+Math.random()*20)}
  await sleep(500)
  const seen=await reader.evaluate(()=>window.seen),own=await author.evaluate(()=>window.replica.getSnapshot())
  const lag=await reader.evaluate(()=>window.lag),seen2=await plain.evaluate(()=>window.seen),lag2=await plain.evaluate(()=>window.lag)
  const q=(v,p)=>{const s=v.filter(x=>Number.isFinite(x)).sort((a,b)=>a-b);return s.length?Math.round(s[Math.min(s.length-1,Math.floor(s.length*p))]*100)/100:null}
  const screen=sent.map((s,i)=>seen['t'+i]-s.abs),pushed=sent.map(s=>s.pushed),resolved=sent.map(s=>s.resolved)
  const screen2=sent.map((s,i)=>seen2['t'+i]-s.abs),inPage=sent.map((s,i)=>lag['t'+i]),inPage2=sent.map((s,i)=>lag2['t'+i])
  console.log(JSON.stringify({at:new Date().toISOString(),label,bundle:bundle.split('/').pop(),edits:+edits,gap:+gap,prefillKB:+prefillKB,missing:screen.filter(x=>!Number.isFinite(x)).length,
    screen50:q(screen,.5),screen95:q(screen,.95),screenMin:q(screen,0),pushed50:q(pushed,.5),pushed95:q(pushed,.95),resolved50:q(resolved,.5),resolved95:q(resolved,.95),
    earlyReaderFrameToScreen50:q(inPage,.5),earlyReaderFrameToScreen95:q(inPage,.95),savedFirstScreen50:q(screen2,.5),savedFirstScreen95:q(screen2,.95),savedFirstReaderFrameToScreen50:q(inPage2,.5),savedFirstReaderFrameToScreen95:q(inPage2,.95),authorPending:own.pending,authorStatus:own.status}))
}finally{
  await browser.close();for(const s of sockets)s.terminate();site.close();site.closeAllConnections()
  try{process.kill(-server.pid,'SIGKILL')}catch{}
  rmSync(base,{recursive:true,force:true})
}
