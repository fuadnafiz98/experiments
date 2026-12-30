export const packages=['@electric-sql/client@1.5.28','pg@8.23.1']
const api=(port,database)=>`import {createServer} from 'node:http';import pg from 'pg'
const pool=new pg.Pool({port:${database},host:'127.0.0.1',user:'postgres',password:'lab',database:'lab'})
createServer(async(q,r)=>{try{let body='';for await(const d of q)body+=d;const e=JSON.parse(body)
  await pool.query('insert into edits(id,room,text) values($1,$2,$3)',[e.id,e.room,e.text]);r.end('ok')}
  catch(e){r.statusCode=500;r.end(e.message)}}).listen(${port},'127.0.0.1')`
export async function start(c){
  const database=c.freePort(),port=c.freePort(),write=c.freePort(),net=await c.network()
  const db=await c.docker('postgres:17-alpine',{label:'db',args:['--network',net],ports:{[database]:5432},env:{POSTGRES_PASSWORD:'lab',POSTGRES_DB:'lab'},command:['-c','wal_level=logical']})
  for(let i=0;;i++){try{await db.exec('psql','-h','127.0.0.1','-U','postgres','-d','lab','-v','ON_ERROR_STOP=1','-c','create table edits(id text primary key,room text not null,text text not null);create index on edits(room)');break}catch(e){if(i>100)throw e;await c.pause(300)}}
  await c.docker('electricsql/electric:1.8.1',{label:'electric',args:['--network',net],ports:{[port]:3000},env:{DATABASE_URL:`postgresql://postgres:lab@${db.name}:5432/lab?sslmode=disable`,ELECTRIC_INSECURE:'true',ELECTRIC_USAGE_REPORTING:'false'}})
  for(let i=0;;i++){
    if((await fetch(`http://127.0.0.1:${port}/v1/health`).then(r=>r.json()).catch(()=>({}))).status==='active')break
    if(i>360)throw Error('electric not active');await c.pause(250)
  }
  await c.spawn('node',['--input-type=module','-e',api(write,database)])
  await c.listening(write);return {port,write}
}
export async function open({port,write},room,me,seen){
  const {ShapeStream}=await import('@electric-sql/client')
  const stream=new ShapeStream({url:`http://127.0.0.1:${port}/v1/shape`,params:{table:'edits',where:'room = $1',params:[room]}})
  await new Promise((ok,no)=>stream.subscribe(messages=>{
    for(const m of messages){
      if(m.value)seen(m.value.text)
      else if(m.headers.control==='up-to-date')ok()
    }
  },e=>{console.error(e);no(e)}))
  return {edit:async(id,text)=>{
    const r=await fetch(`http://127.0.0.1:${write}/`,{method:'POST',headers:{'content-type':'application/json'},body:JSON.stringify({id,room,text})})
    const answer=await r.text();if(!r.ok)throw Error(answer)
  }}
}
