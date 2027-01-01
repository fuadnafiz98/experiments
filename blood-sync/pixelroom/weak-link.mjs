// Run from pixelroom after npm run build. Optional second ESM bundle for comparison.
import {chromium} from 'playwright-core'
import {startServer} from './server.mjs'
import {mkdtemp,readFile,rm} from 'node:fs/promises'
import {tmpdir} from 'node:os'
import {join} from 'node:path'
import {setTimeout as sleep} from 'node:timers/promises'
import assert from 'node:assert/strict'

const dataDir=await mkdtemp(join(tmpdir(),'weak-link-'))
let server,browser
try{
  server=await startServer({port:0,host:'127.0.0.1',dataDir,publicOrigin:null})
  const base='http://127.0.0.1:'+server.port
  browser=await chromium.launch({executablePath:process.env.CHROMIUM??'/usr/bin/chromium',args:['--no-sandbox']})
  async function experiment(room,file){
    const context=await browser.newContext()
    const page=await context.newPage()
    const body=await readFile(file,'utf8')
    await page.route('**/client.js',r=>r.fulfill({contentType:'text/javascript',body}))
    const stats={room,rttMs:400,upKbps:64,downKbps:256,sockets:0,upBytes:0,downBytes:0,refusals:0,lostAcks:0}
    const attempts=new Set()
    await page.routeWebSocket('**/socket/'+room,socket=>{
      stats.sockets++
      const upstream=socket.connectToServer()
      let closed=false
      const timers=new Set()
      function cancel(){
        closed=true
        for(const t of timers)clearTimeout(t)
        timers.clear()
      }
      socket.onClose(()=>{cancel();upstream.close()})
      upstream.onClose(()=>{cancel();socket.close()})
      // Serialize frames in each direction, then add propagation delay.
      function pipe(rate,key,deliver){
        let free=0
        return text=>{
          if(closed)return
          const bytes=Buffer.byteLength(text)
          stats[key]+=bytes
          free=Math.max(free,performance.now())+8*bytes/rate
          const t=setTimeout(()=>{
            timers.delete(t)
            if(!closed)deliver(text)
          },free-performance.now()+stats.rttMs/2)
          timers.add(t)
        }
      }
      const down=pipe(stats.downKbps,'downBytes',text=>{
        const m=JSON.parse(text)
        if((m.op==='ack'||m.op==='acks')&&!stats.lostAcks){
          stats.lostAcks++
          cancel()
          socket.close()
          upstream.close()
        }else socket.send(text)
      })
      upstream.onMessage(down)
      socket.onMessage(pipe(stats.upKbps,'upBytes',text=>{
        const {op,v,room,g,id}=JSON.parse(text)
        if(op==='push'&&attempts.size<3&&!attempts.has(id)){
          attempts.add(id)
          stats.refusals++
          down(JSON.stringify({v,room,g,id,op:'error',error:'overload'}))
        }else upstream.send(text)
      }))
    })
    await context.request.get(base+'/api/me')
    await page.goto(base+'/health')
    await page.evaluate(async room=>{
      const {createReplica}=await import('/client.js')
      window.replica=createReplica({endpoint:'/socket',room,key:'test',initial:[],
        reduce:(s,a)=>[...s,a.pixels[1]]})
      await replica.start()
    },room)
    const settled=()=>page.waitForFunction(()=>replica.getSnapshot().status==='synced',null,{timeout:60000})
    await settled()
    await context.setOffline(true)
    await page.waitForFunction(()=>replica.getSnapshot().status==='offline')
    const start=performance.now()
    const edits=await page.evaluate(async()=>{
      const values=[]
      for(let i=1;i<=8;i++){
        const start=performance.now()
        await replica.send({kind:'draw',pixels:[42,i]})
        values.push(performance.now()-start)
      }
      return values
    })
    stats.maxLocalEditMs=Math.max(...edits)
    assert.equal(await page.evaluate(()=>replica.getSnapshot().pending),8)
    await sleep(Math.max(0,30000-(performance.now()-start)))
    stats.offlineMs=performance.now()-start
    const recovery=performance.now()
    await context.setOffline(false)
    await settled()
    stats.recoveryMs=performance.now()-recovery
    stats.snapshot=await page.evaluate(()=>replica.getSnapshot())
    assert.deepEqual(stats.snapshot,{status:'synced',pending:0,cursor:'8',value:[1,2,3,4,5,6,7,8]})
    assert.ok(stats.refusals>=1)
    assert.equal(stats.lostAcks,1)
    await context.close()
    return stats
  }
  const trials=[experiment('updated','../browser/dist/index.js')]
  if(process.argv[2])trials.push(experiment('baseline',process.argv[2]))
  console.log(JSON.stringify(await Promise.all(trials),null,2))
}finally{
  await browser?.close()
  await server?.close()
  await rm(dataDir,{recursive:true,force:true})
}
