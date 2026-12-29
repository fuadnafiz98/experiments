import {startServer} from './server.mjs'
import {chromium} from 'playwright-core'
import {WebSocket} from 'ws'
import * as Y from '../sync/adapters/node_modules/yjs/dist/yjs.mjs'
import {mkdtemp,writeFile,rm,readFile} from 'node:fs/promises'
import {tmpdir} from 'node:os'
import {join,resolve} from 'node:path'
import {execFileSync} from 'node:child_process'
import {once} from 'node:events'
import {setTimeout as wait} from 'node:timers/promises'
import assert from 'node:assert/strict'
const dir=await mkdtemp(join(tmpdir(),'studio-film-')),frames=[],results=[]
let server,browser,base,a,b
const sessions=[],users=[],errors=[]
const dest=resolve(process.argv[2]||'.')
async function frame(caption,seconds=.23,page=a){
  await page.evaluate(caption=>{
    let el=document.querySelector('#film')
    if(!el){
      el=document.createElement('div')
      el.id='film'
      Object.assign(el.style,{position:'fixed',bottom:'0',left:'0',right:'0',zIndex:500,pointerEvents:'none',height:'46px',
        background:'#241e37',color:'white',display:'flex',alignItems:'center',gap:'18px',padding:'0 30px',font:'560 16px Inter, sans-serif'})
      const tag=document.createElement('b')
      tag.textContent='BLOOD SYNC'
      tag.style.cssText='font-size:12px;letter-spacing:2px;color:#c5abff;border-right:1px solid #635683;padding-right:20px'
      el.append(tag,document.createElement('span'));document.body.append(el)
    }
    el.lastChild.textContent=caption
  },caption)
  const name='f'+frames.length+'.png'
  await page.screenshot({path:join(dir,name)})
  frames.push({name,seconds})
}
const sync=p=>p.locator('[data-status=synced]').waitFor()
async function open(page,path){
  await page.goto(base+path)
  await sync(page)
  await page.evaluate(()=>document.fonts.ready)
}
async function guest(){
  const response=await fetch(base+'/api/me')
  return {cookie:response.headers.get('set-cookie').split(';')[0],person:await response.json()}
}
async function connect(app,room,user,i){
  const ws=new WebSocket(base.replace('http','ws')+'/'+app+'/'+room,{headers:{Cookie:user.cookie,Origin:base}})
  const hello=JSON.parse((await once(ws,'message'))[0])
  assert.equal(hello.user,user.person.id)
  const s={ws,i,person:user.person,g:hello.g}
  ws.on('error',()=>{})
  ws.on('message',raw=>{
    const f=JSON.parse(raw)
    if(f.op==='ack'){
      assert.equal(f.id,'move'+i)
      s.receipt=f.seq
    }else if(f.op==='error')s.error=f.error
  })
  sessions[i]=s
}
async function release(app,room,action,check,label){
  for(let i=0;i<500;i+=25)await Promise.all(users.slice(i,i+25).map((u,j)=>connect(app,room,u,i+j)))
  assert.equal(sessions.filter(s=>s.ws.readyState===1).length,500)
  const inputs=sessions.map(({g,i,person})=>{
    const id='move'+i
    return JSON.stringify({v:1,room,g,op:'push',id,data:Buffer.from(JSON.stringify({id,action:action(person,i)})).toString('base64')})
  })
  await frame('500 connected clients   /   '+label,1.35)
  const start=performance.now()
  for(const s of sessions)s.ws.send(inputs[s.i])
  const dispatchMs=performance.now()-start
  let done=false
  const verify=check().then(()=>{done=true;return performance.now()-start})
  while(!done&&performance.now()-start<18000){
    const ack=sessions.filter(s=>s.receipt).length
    await frame(label+'   /   '+ack+' of 500 acknowledged',.17)
    if(sessions.some(s=>s.error))throw Error('Rejected '+sessions.find(s=>s.error).error)
  }
  const browserMs=await verify
  for(let i=0;i<100&&!sessions.every(s=>s.receipt);i++)await wait(30)
  assert.ok(sessions.every(s=>s.receipt))
  assert.equal(new Set(sessions.map(s=>s.receipt)).size,500)
  const report={app,clients:500,acks:500,dispatchMs,browserMs}
  results.push(report)
  console.log(report)
  for(const s of sessions)s.ws.terminate()
  sessions.length=0
  await wait(600)
}
const identifier=i=>String(i+1).padStart(3,'0')
try{
  server=await startServer({host:'127.0.0.1',port:0,publicOrigin:null,dataDir:join(dir,'db')})
  base='http://127.0.0.1:'+server.port
  browser=await chromium.launch({executablePath:'/usr/bin/chromium',args:['--no-sandbox']})
  ;[a,b]=await Promise.all([0,1].map(()=>browser.newPage({viewport:{width:1440,height:900}})))
  for(const p of [a,b]){p.setDefaultTimeout(20000);p.on('pageerror',err=>errors.push(err.message))}
  for(let i=0;i<500;i+=25)users.push(...await Promise.all(Array.from({length:25},guest)))
  assert.equal(new Set(users.map(u=>u.person.id)).size,500)
  await open(a,'/?room=camp')
  await a.getByRole('button',{name:'Demo collaborators'}).click()
  const chat=(u,i)=>({kind:'chat',message:{author:u,id:'move'+i,text:['The trail is clear','Meet at the dock','I packed the pencils','See you at sunrise','Look for the heron'][i%5]+' · '+identifier(i),time:Date.now(),reactions:{}}})
  await release('socket','camp',chat,async()=>{
    const stored=await a.evaluate(async()=>{
      const db=await new Promise(r=>{const open=indexedDB.open('blood-browser-v1');open.onsuccess=()=>r(open.result)})
      try {
        for(let i=0;i<180;i++){
          const rows=await new Promise(r=>{const q=db.transaction('replicas').objectStore('replicas').getAll();q.onsuccess=()=>r(q.result)})
          const hit=rows.find(row=>row.cursor==='500'&&row.state.messages.length===504)
          if(hit)return hit.state.messages.slice(4).map(m=>[m.id,m.author.id,m.text])
          await new Promise(r=>setTimeout(r,100))
        }
      }finally{db.close()}
    })
    assert.equal(stored?.length,500)
    const byId=new Map(stored.map(([key,id,text])=>[key,{id,text}]))
    users.forEach(({person},i)=>assert.deepEqual(byId.get('move'+i),{id:person.id,text:chat(person,i).message.text}))
  },'Chat   ·   One message per client')
  assert.equal(await a.locator('article').count(),60)
  await frame('500 messages saved   /   60 rendered in the chat window',1.8)
  const log=a.locator('.pr-chat-log')
  await log.evaluate(el=>el.scrollTop=0)
  await frame('Scroll back to load more of the conversation',.9)
  await a.getByText('Show earlier messages').click()
  await a.waitForFunction(()=>document.querySelectorAll('article').length===120)
  await frame('Earlier messages loaded from local storage',.95)
  await Promise.all([a,b].map(p=>open(p,'/studio.html?mode=notes&room=journal')))
  const journal=p=>p.getByLabel('Journal',{exact:true})
  const seed=await journal(a).inputValue()
  await wait(2700)
  await frame('Field notes   /   Two browsers editing one shared journal',1.5)
  await a.locator('[data-status]').click()
  await journal(a).press('Control+End')
  for(const piece of ['Two ','herons ','landed ','on the ','dock.']){
    await a.keyboard.insertText(piece)
    await frame('Browser A   /   Writing offline',.36)
  }
  await frame('Browser A   /   Five edits queued in IndexedDB',1.05)
  await journal(b).fill(seed.replace('the river','the winding river').replace('7 am','6 am'))
  await sync(b)
  await frame('Browser B   /   Changing the route and start time while A is offline',2,b)
  await a.locator('[data-status=offline]').click()
  await frame('Reconnecting   /   Merging both sets of edits',.6)
  await Promise.all([a,b].map(p=>p.waitForFunction(()=>{
    const text=document.querySelector('textarea').value
    return text.includes('6 am')&&text.includes('winding river')&&text.endsWith('dock.')
  })))
  await sync(a)
  assert.equal(await journal(a).inputValue(),await journal(b).inputValue())
  await frame('Both journals match   /   6 am start, winding river and the new observation',2.2)
  await b.close()
  await open(a,'/studio.html?mode=notes&room=signatures')
  const template=new Y.Doc()
  template.clientID=1
  template.getText('note').insert(0,seed)
  const baseUpdate=Y.encodeStateAsUpdate(template)
  const sign=(_,i)=>{
    const doc=new Y.Doc()
    Y.applyUpdate(doc,baseUpdate)
    const v=Y.encodeStateVector(doc)
    doc.clientID=i+2
    doc.getText('note').insert(seed.length,'#'+identifier(i)+' ')
    const update=Buffer.from(Y.encodeStateAsUpdate(doc,v)).toString('base64')
    doc.destroy()
    return {update}
  }
  await release('notes','signatures',sign,async()=>{
    await a.waitForFunction(()=>new Set(document.querySelector('textarea').value.match(/#\d+/g)).size===500)
    const text=await journal(a).inputValue()
    assert.equal(text.match(/#\d+/g).length,500)
    for(let i=0;i<500;i++)assert.ok(text.includes('#'+identifier(i)))
  },'Journal   ·   All 500 insert at the same position')
  await frame('500 unique signatures merged   /   No overwritten inserts',1)
  for(let i=1;i<=12;i++){
    await journal(a).evaluate((el,n)=>el.scrollTop=(el.scrollHeight-el.clientHeight)*n/12,i)
    await frame('500 unique signatures merged   /   No overwritten inserts',.12)
  }
  await frame('Every signature verified in the browser',1.4)
  await open(a,'/studio.html?mode=meadow&room=flowers')
  const move=(u,i)=>({name:u.name,team:u.avatar,cell:(i*137+31)%500})
  await release('meadow','flowers',move,async()=>{
    await a.locator('[data-total="500"]').waitFor()
    const cells=await a.locator('.plot').evaluateAll(nodes=>nodes.map(el=>el.ariaLabel))
    const teams=['Violet','Coral','Sky','Honey','Mint','Rose']
    for(const {person,i} of sessions){
      const {cell}=move(person,i)
      assert.equal(cells[cell],'Plot '+(cell+1)+' · '+teams[person.avatar])
    }
  },'Meadow rush   ·   One simultaneous planting burst')
  await frame('500 plots verified   /   Six teams, one completed match',2.6)
  assert.deepEqual(errors,[])
  await writeFile(join(dest,'studio-results.json'),JSON.stringify({browserObserversPerBurst:1,uniqueAuthenticatedUsers:500,results},null,2))
  await writeFile(join(dir,'frames.txt'),frames.map(f=>"file '"+f.name+"'\nduration "+f.seconds).join('\n')+"\nfile '"+frames.at(-1).name+"'\n")
  execFileSync('ffmpeg',['-hide_banner','-loglevel','error','-y','-f','concat','-safe','0','-i',join(dir,'frames.txt'),'-vf','fps=30','-an','-c:v','libx264','-preset','fast','-crf','17','-pix_fmt','yuv420p','-movflags','+faststart',join(dest,'studio.mp4')])
}finally{
  for(const s of sessions)if(s)s.ws.terminate()
  await browser?.close();await server?.close();await rm(dir,{recursive:true,force:true})
}
