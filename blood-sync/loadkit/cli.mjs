import {fork} from 'node:child_process'
import {fileURLToPath} from 'node:url'
import {readFileSync,writeFileSync,mkdirSync,renameSync,existsSync} from 'node:fs'
import {join} from 'node:path'
import {randomUUID} from 'node:crypto'
import {plan,check,describe,execute,partition,merge} from './engine.mjs'
import {connect} from './transport.mjs'

const [command,file,out,run=randomUUID().slice(0,16),index,epoch]=process.argv.slice(2)
const p=plan(file)
check(/^[a-zA-Z0-9_-]{1,24}$/.test(run),'invalid run ID')
const path=i=>join(out,run+'-'+i+'.json')
function save(i,data){
  const final=path(i),tmp=final+'.tmp'
  writeFileSync(tmp,JSON.stringify(data,null,2)+'\n',{flag:'wx'})
  renameSync(tmp,final)
}
function combine(){
  const result=merge(p,Array.from({length:p.workers},(_,i)=>JSON.parse(readFileSync(path(i)))))
  save('summary',result)
  console.log(JSON.stringify(result,null,2))
  if(!result.passed)process.exitCode=1
}
if(command==='plan'){
  console.log(JSON.stringify(describe(p),null,2))
}else if(command==='merge'){
  combine()
}else if(command==='local'){
  check(p.workers<=16,'use worker mode across separate hosts for larger plans')
  const children=[]
  let ready=0,ended=false
  const stop=()=>{for(const c of children)if(c.exitCode===null)c.kill()}
  process.once('SIGINT',stop);process.once('SIGTERM',stop)
  try{
    await Promise.all(Array.from({length:p.workers},(_,i)=>new Promise((resolve,reject)=>{
      const child=fork(fileURLToPath(import.meta.url),['worker',file,out,run,String(i),'auto'],{stdio:['ignore','inherit','inherit','ipc']})
      children.push(child)
      child.once('error',reject)
      child.once('exit',code=>code===0?resolve():reject(Error('worker '+i+' failed')))
      child.once('message',m=>{
        if(m!=='ready'||ended)return
        if(++ready===p.workers){
          const start=Date.now()+500
          for(const c of children)c.send(start)
        }
      })
    })))
    combine()
  }finally{ended=true;stop()}
}else if(command==='worker'){
  const shard=partition(p,Number(index))
  mkdirSync(out,{recursive:true})
  check(!existsSync(path(shard.i)),'choose a new run ID')
  const interrupted=()=>process.exit(1);if(process.send)process.on('disconnect',interrupted)
  if(epoch!=='auto'||!process.send)check(Number.isSafeInteger(+epoch)&&+epoch>Date.now()&&+epoch<=Date.now()+3600000,'expected a future start time within one hour')
  const driver=await connect(p,shard,run)
  try{
    const start=epoch==='auto'&&process.send?await new Promise(resolve=>{
      process.once('message',resolve);process.send('ready')
    }):Number(epoch)
    check(Number.isSafeInteger(start)&&start<=Date.now()+3600000,'expected a start time within one hour in Unix milliseconds')
    check(start+p.duration+p.timeoutMs<driver.permitUntil,'load test permit expires before completion')
    const result=await execute(p,shard,driver,start,run)
    save(shard.i,result)
  }finally{driver.close();process.off('disconnect',interrupted);if(process.connected)process.disconnect()}
}else throw Error('use plan, local, worker or merge')
