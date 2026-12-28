import {chromium} from 'playwright-core'
import {readFile,writeFile} from 'node:fs/promises'
import {strict as assert} from 'node:assert'
import {createHash} from 'node:crypto'
import {random} from '../sync/adapters/lab/random.mjs'
import {shrink} from '../sync/adapters/lab/shrink.mjs'

const source=await readFile(new URL('../browser/dist/index.js',import.meta.url),'utf8')
const browser=await chromium.launch({executablePath:process.env.CHROMIUM??'/usr/bin/chromium',args:['--no-sandbox']})
const page=await browser.newPage()
await page.route('http://127.0.0.1/**',r=>r.request().url().endsWith('client.js')?
  r.fulfill({contentType:'text/javascript',body:source}):r.fulfill({contentType:'text/html',body:'<title>Clock lab</title>'}))
await page.goto('http://127.0.0.1/')
let serial=0
async function scenario(seed,events,broken=false){
  return page.evaluate(async({seed,events,key,broken})=>{
    const {createReplica}=await import('/client.js')
    const nativeTimeout=window.setTimeout,nativeClear=window.clearTimeout
    const saved={setTimeout,clearTimeout,setInterval,clearInterval,WebSocket}
    const rng=Math.random
    const timers=new Map(),history=[],trace=[],receipts=new Map()
    let now=0,timer=0,request=0,ws,fault,barrier
    function schedule(fn,ms,repeat=false){
      const id=++timer
      timers.set(id,{fn,at:now+Math.floor(ms),period:repeat?Math.floor(ms):0})
      return id
    }
    Object.defineProperty(performance,'now',{configurable:true,value:()=>now})
    Object.defineProperty(crypto,'randomUUID',{configurable:true,value:()=>'req'+(++request)})
    Math.random=()=>{seed^=seed<<13;seed^=seed>>>17;seed^=seed<<5;return (seed>>>0)/4294967296}
    window.setTimeout=(fn,ms)=>schedule(fn,ms)
    window.setInterval=(fn,ms)=>schedule(fn,ms,true)
    window.clearTimeout=window.clearInterval=id=>timers.delete(id)
    const base={v:1,room:'clock',g:'original'}
    class VirtualSocket {
      static OPEN=1
      readyState=1
      bufferedAmount=0
      constructor(){
        ws=this
        this.reply({op:'hello',tenant:'t',user:'u',device:'d'})
      }
      close(){this.readyState=3}
      reply(frame){
        schedule(async()=>{
          if(this.readyState!==1)return
          const fence=frame.op==='hello'||frame.op==='page'
          if(fence)barrier=Promise.withResolvers()
          this.onmessage({data:JSON.stringify({...base,...frame})})
          if(fence){
            let t
            try{await Promise.race([barrier.promise,new Promise((_,reject)=>{
              t=nativeTimeout(()=>reject(Error('IndexedDB barrier stalled')),3000)
            })])}finally{nativeClear(t)}
          }
        },10+Math.random()*65)
      }
      send(text){
        const {op,id,after,data,next}=JSON.parse(text)
        trace.push([now,op,id??next,after])
        if(op==='pull'){
          barrier?.resolve()
          this.reply({op:'page',id,after,head:String(history.length),next:String(history.length),deltas:history.slice(+after)})
        }else if(op==='applied')barrier?.resolve()
        else if(op==='push'){
          const f=fault
          fault=null
          if(f==='busy'||f==='overload'){this.reply({op:'error',id,error:f});return}
          if(!receipts.has(id)||broken){
            history.push(data)
            receipts.set(id,history.length)
          }
          if(f==='lost')return
          this.reply({op:'ack',id,seq:String(receipts.get(id))})
        }
      }
    }
    window.WebSocket=VirtualSocket
    const replica=createReplica({endpoint:'/socket',room:'clock',key,initial:[],reduce:(s,n)=>[...s,n]})
    async function drain(){
      for(let n=0;n<100;n++){
        await Promise.resolve()
        const snap=replica.getSnapshot()
        if(snap.status==='synced'&&!snap.pending)return
        const pair=[...timers].sort((a,b)=>a[1].at-b[1].at||a[0]-b[0])[0]
        if(!pair)throw Error('stuck '+snap.status)
        const [id,t]=pair
        now=t.at
        if(t.period)t.at+=t.period
        else timers.delete(id)
        await t.fn()
      }
      throw Error('virtual progress bound exceeded')
    }
    try{
      await replica.start()
      await drain()
      const expected=[]
      for(const event of events){
        if(event==='offline')replica.pause()
        fault=event
        expected.push(expected.length+1)
        await replica.send(expected.length)
        if(event==='offline')replica.resume()
        await drain()
        const state=replica.getSnapshot()
        if(state.value.length>expected.length)return {failure:'duplicate-commit'}
        if(JSON.stringify(state.value)!==JSON.stringify(expected)||+state.cursor!==expected.length)return {failure:'wrong-history'}
      }
      return {trace,now}
    }finally{
      replica.stop()
      Object.assign(window,saved)
      Math.random=rng
      delete performance.now
      delete crypto.randomUUID
    }
  },{seed,events,key:'case'+(++serial),broken})
}
const runs=Number(process.argv[2]??16),first=Number(process.argv[3]??1),digests=[]
try{
  for(let seed=first;seed<first+runs;seed++){
    const pick=random(seed)
    const events=Array.from({length:12},()=>['edit','offline','busy','overload','lost'][pick(5)])
    const result=await scenario(seed,events)
    if(result.failure){
      const reduced=await shrink(events,result.failure,async list=>(await scenario(seed,list)).failure)
      await writeFile('browser-failure-'+seed+'.json',JSON.stringify({seed,...reduced}))
      throw Error('seed '+seed+' '+result.failure)
    }
    assert.deepEqual(await scenario(seed,events),result)
    digests.push(createHash('sha256').update(JSON.stringify(result)).digest('hex'))
  }
  // Negative control: a server that appends again after losing a receipt.
  const input=['busy','edit','offline','edit','lost','edit','overload','edit']
  const test=async list=>(await scenario(17,list,true)).failure
  const control=await shrink(input,await test(input),test)
  assert.deepEqual(control.events,['lost'])
  console.log(JSON.stringify({first,runs,passes:2,control,digests}))
}finally{await browser.close()}
