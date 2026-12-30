export const packages=['jazz-tools@2.0.0-beta.11','ws@8']
export async function start(c){
  const port=c.freePort(),{execFileSync}=await import('node:child_process')
  execFileSync(process.execPath,[c.home+'/node_modules/jazz-tools/bin/jazz-tools.js','generate'],{cwd:c.home+'/jazz',stdio:['ignore',2,2]})
  await c.spawn('node',['--input-type=module','-e',`import {createServer} from 'node:http';import {createJazz,acceptDeviceAccounts,sqlite,files} from 'jazz-tools/backend'
    import {app} from './jazz/jazz.generated.ts';import permissions from './jazz/jazz.permissions.json' with {type:'json'}
    const dir=process.env.TMPDIR+'/jazz',jazz=createJazz({app,permissions,store:sqlite({path:dir+'/db',blobs:files({dir:dir+'/blobs'})}),authenticate:acceptDeviceAccounts});await jazz.ready()
    const server=createServer((q,r)=>jazz.nodeHandler(q,r,()=>{r.statusCode=404;r.end()}));await jazz.attach(server);server.listen(${port},'127.0.0.1')`],{JAZZ_TELEMETRY:'0',DO_NOT_TRACK:'1'})
  await c.listening(port);return {port,permissions:c.home+'/jazz/jazz.permissions.json'}
}
export async function open({port,permissions},room,me,seen){
  const {createJazzClient}=await import('jazz-tools/backend'),{app}=await import('./jazz/jazz.generated.ts'),{readFileSync}=await import('node:fs')
  const session=await createJazzClient({app,permissions:JSON.parse(readFileSync(permissions)),serverUrl:`http://127.0.0.1:${port}/jazz`,initial:'device',driver:{type:'memory'}})
  const db=session.db
  await new Promise((ok,no)=>db.subscribe(app.edits.where({room}),rows=>{rows.forEach(r=>seen(r.text));ok()},{tier:'remote'}))
  return {edit:(id,text)=>db.insert(app.edits,{key:id,room,text}).wait({tier:'global'})}
}
