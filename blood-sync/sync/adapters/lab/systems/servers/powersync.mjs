export const packages=['@powersync/node@1.4.1','@powersync/common@2.5.1','better-sqlite3@13.2.0','pg@8.23.1']
const secret='blood-lab-shared-secret-of-at-least-32-bytes'
const api=(port,database)=>`import {createServer} from 'node:http';import pg from 'pg'
const pool=new pg.Pool({port:${database},host:'127.0.0.1',user:'postgres',password:'lab',database:'lab'})
createServer(async(q,r)=>{try{let body='';for await(const d of q)body+=d
  for(const e of JSON.parse(body))await pool.query('insert into edits(id,room,text) values($1,$2,$3) on conflict(id) do update set room=excluded.room,text=excluded.text',[e.id,e.room,e.text]);r.end('ok')}
  catch(e){r.statusCode=500;r.end(e.message)}}).listen(${port},'127.0.0.1')`
export async function start(c){
  const database=c.freePort(),port=c.freePort(),write=c.freePort(),net=await c.network()
  const db=await c.docker('postgres:17-alpine',{label:'db',args:['--network',net],ports:{[database]:5432},env:{POSTGRES_PASSWORD:'lab',POSTGRES_DB:'lab'},command:['-c','wal_level=logical']})
  const sql=async(name,text)=>db.exec('psql','-h','127.0.0.1','-U','postgres','-d',name,'-v','ON_ERROR_STOP=1','-c',text)
  for(let i=0;;i++){try{await sql('lab','create table edits(id text primary key,room text not null,text text not null);create publication powersync for table edits');break}catch(e){if(i>100)throw e;await c.pause(300)}}
  await sql('lab','create database storage')
  const url=name=>`postgresql://postgres:lab@${db.name}:5432/${name}`
  await c.docker('journeyapps/powersync-service:1.32.4',{label:'service',args:['--network',net,'-v',c.home+'/powersync:/config:ro'],ports:{[port]:8080},env:{POWERSYNC_CONFIG_PATH:'/config/service.yaml',PS_SOURCE:url('lab'),PS_STORAGE:url('storage'),PS_KEY:Buffer.from(secret).toString('base64url')}})
  await c.answers(`http://127.0.0.1:${port}/probes/liveness`)
  await c.spawn('node',['--input-type=module','-e',api(write,database)])
  await c.listening(write);return {port,write,dir:c.dir}
}
export async function open({port,write,dir},room,me,seen){
  const {PowerSyncDatabase,Schema,Table,column}=await import('@powersync/node'),{createHmac}=await import('node:crypto')
  const part=v=>Buffer.from(JSON.stringify(v)).toString('base64url')
  const token=()=>{const now=Math.floor(Date.now()/1000),body=part({alg:'HS256',kid:'lab',typ:'JWT'})+'.'+part({sub:me,room,aud:'lab',iat:now,exp:now+3600});return body+'.'+createHmac('sha256',secret).update(body).digest('base64url')}
  const db=new PowerSyncDatabase({schema:new Schema({edits:new Table({room:column.text,text:column.text})}),database:{dbFilename:me+'.db',dbLocation:dir}})
  await db.init()
  await new Promise(ok=>{
    db.query({sql:'SELECT id,text FROM edits'}).differentialWatch().registerListener({onDiff:d=>d.added.forEach(row=>seen(row.text)),onError:e=>console.error(e),onData:()=>ok()});ok()
  })
  await db.connect({
    fetchCredentials:async()=>({endpoint:`http://127.0.0.1:${port}`,token:token()}),
    uploadData:async local=>{
      const transaction=await local.getNextCrudTransaction();if(!transaction)return
      const r=await fetch(`http://127.0.0.1:${write}/`,{method:'POST',body:JSON.stringify(transaction.crud.map(o=>({id:o.id,...o.opData})))})
      const answer=await r.text();if(!r.ok)throw Error(answer)
      await transaction.complete()
    }
  })
  await db.waitForFirstSync()
  return {edit:(id,text)=>db.execute('INSERT INTO edits(id,room,text) VALUES(?,?,?)',[id,room,text])}
}
