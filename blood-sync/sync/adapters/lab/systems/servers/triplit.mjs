export const packages=['@triplit/server@1.1.8','@triplit/client@1.0.50','better-sqlite3@13.2.0','jsonwebtoken@9']
export async function start(c){
  const port=c.freePort(),{randomBytes}=await import('node:crypto'),{createRequire}=await import('node:module')
  const jwt=createRequire(c.home+'/')('jsonwebtoken'),secret=randomBytes(32).toString('hex')
  await c.spawn('node',['--input-type=module','-e',`import {createTriplitHonoServer} from '@triplit/server/hono';import {createTriplitStorageProvider} from '@triplit/server/storage'
    import {serve} from '@hono/node-server';import {createNodeWebSocket} from '@hono/node-ws';import {Hono} from 'hono'
    const app=new Hono(),ws=createNodeWebSocket({app})
    await createTriplitHonoServer({storage:await createTriplitStorageProvider('sqlite'),jwtSecret:process.env.JWT_SECRET,projectId:'lab'},ws.upgradeWebSocket,console.error,app)
    ws.injectWebSocket(serve({fetch:app.fetch,port:${port},hostname:'127.0.0.1'}))`],{JWT_SECRET:secret,LOCAL_DATABASE_URL:c.dir+'/triplit.db'})
  await c.listening(port)
  return {port,token:jwt.sign({'x-triplit-token-type':'anon'},secret)}
}
export async function open({port,token},room,me,seen){
  const {TriplitClient}=await import('@triplit/client')
  const client=new TriplitClient({serverUrl:`http://127.0.0.1:${port}`,token})
  await new Promise((ok,no)=>client.subscribe(client.query('edits').Where('room','=',room),rows=>rows.forEach(r=>seen(r.text)),no,{onRemoteFulfilled:ok}))
  return {edit:(id,text)=>client.insert('edits',{id,room,text})}
}
