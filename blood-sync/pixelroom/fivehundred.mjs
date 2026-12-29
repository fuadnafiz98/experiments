import {startServer} from './server.mjs'
import {chromium} from 'playwright-core'
import {WebSocket} from 'ws'
import {mkdtemp,writeFile,rm} from 'node:fs/promises'
import {tmpdir} from 'node:os'
import {join} from 'node:path'
import {execFileSync} from 'node:child_process'
import {once} from 'node:events'
import assert from 'node:assert/strict'
const dir=await mkdtemp(join(tmpdir(),'pixel500-')), sockets=[], frames=[]
let server,browser,acks=0,events=0
const output='/workspace/shared/downloads/pixelroom-500.mp4'
try{
 server=await startServer({port:0,host:'127.0.0.1',dataDir:join(dir,'db'),publicOrigin:null})
 const base='http://127.0.0.1:'+server.port, room='crowd'
 browser=await chromium.launch({executablePath:'/usr/bin/chromium',args:['--no-sandbox']})
 const page=await browser.newPage({viewport:{width:1440,height:900}})
 await page.goto(base+'/?room='+room)
 await page.locator('button[data-status="synced"]').waitFor()
 await page.getByRole('button',{name:'Demo collaborators'}).click()
 await page.evaluate(()=>{let e=document.createElement('div');e.id='test-banner';Object.assign(e.style,{position:'fixed',zIndex:'100',bottom:'0',left:'0',right:'0',padding:'12px 24px',background:'#241939',color:'white',font:'600 16px system-ui'});document.body.append(e)})
 async function shot(label,seconds=0.25){
  await page.locator('#test-banner').evaluate((e,t)=>e.textContent=t,label)
  const name='f'+String(frames.length).padStart(3,'0')+'.png'
  await page.screenshot({path:join(dir,name)})
  frames.push({name,seconds})
 }
 await shot('500 authenticated clients • one shared Pixelroom',1.5)
 async function connect(i){
  const res=await fetch(base+'/api/me'),cookie=res.headers.get('set-cookie').split(';')[0]
  const person=await res.json()
  const ws=new WebSocket(base.replace('http','ws')+'/socket/'+room,{headers:{Cookie:cookie,Origin:base}})
  const [raw]=await once(ws,'message'),hello=JSON.parse(raw)
  ws.on('error',()=>{})
  ws.on('message',raw=>{const m=JSON.parse(raw);if(m.op==='ack')acks++;if(m.op==='event'||m.op==='changed')events++})
  sockets.push({ws,person,g:hello.g,i})
 }
 for(let i=0;i<500;i+=25){await Promise.all(Array.from({length:25},(_,j)=>connect(i+j)));if(i%100===0)await shot('Connecting clients • '+(i+25)+' / 500',.4)}
 assert.equal(sockets.length,500)
 await shot('500 connected • each client will submit an edit',1)
 const colors=[0xf2d795,0xe8a278,0xc76d66,0x8b64e8,0x74bce4,0x58c5ba]
 for(let offset=0;offset<500;offset+=25){
  for(const {ws,g,i} of sockets.slice(offset,offset+25)){
   const id='paint'+i
   const x=35+(i%50),y=3+Math.floor(i/50)
   const packet={id,action:{kind:'draw',pixels:[y*144+x,colors[i%colors.length]]}}
   ws.send(JSON.stringify({v:1,room,g,op:'push',id,data:Buffer.from(JSON.stringify(packet)).toString('base64')}))
  }
  await new Promise(r=>setTimeout(r,350))
  await shot('500 connected • '+acks+' edits acknowledged',.38)
 }
 for(let i=0;i<100&&acks<500;i++)await new Promise(r=>setTimeout(r,100))
 assert.equal(acks,500)
 await page.waitForTimeout(2500)
 const canvas=page.locator('canvas[aria-label="Pixel canvas"]')
 let matches=await canvas.evaluate((el,colors)=>{let c=el.getContext('2d'),n=0;for(let i=0;i<500;i++){let p=c.getImageData(35+i%50,3+Math.floor(i/50),1,1).data;if((p[0]<<16|p[1]<<8|p[2])===colors[i%colors.length])n++}return n},colors)
 assert.equal(matches,500)
 await shot('500 / 500 edits acknowledged • 500 / 500 pixels verified',2)
 const summary={clients:500,websocketConnections:500,browserObservers:1,edits:500,acknowledged:acks,pixelsVerified:matches,notificationsObserved:events}
 await writeFile('/workspace/shared/downloads/pixelroom-500-results.json',JSON.stringify(summary,null,2))
 await writeFile(join(dir,'frames.txt'),frames.map(f=>"file '"+f.name+"'\nduration "+f.seconds).join('\n')+"\nfile '"+frames.at(-1).name+"'\n")
 execFileSync('ffmpeg',['-hide_banner','-loglevel','error','-y','-f','concat','-safe','0','-i',join(dir,'frames.txt'),'-vf','fps=25','-an','-c:v','libx264','-preset','fast','-crf','18','-pix_fmt','yuv420p','-movflags','+faststart',output])
 console.log(JSON.stringify(summary))
}finally{for(const s of sockets)s.ws.terminate();await browser?.close();await server?.close();await rm(dir,{recursive:true,force:true})}
