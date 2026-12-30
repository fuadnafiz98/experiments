import {mkdtempSync,readFileSync,rmSync} from 'node:fs'
import {tmpdir} from 'node:os'
import {join} from 'node:path'
import {execFileSync} from 'node:child_process'
import {randomBytes} from 'node:crypto'
import {gateway,digest} from './gateway.mjs'
import {Rooms} from '../rooms.mjs'

export function credential(user,rooms=['chat'],tenant='one',write=true){
  const token=randomBytes(32).toString('base64url')
  return {token,entry:{hash:digest(token),tenant,user,device:'phone',rooms,write,expires:Date.now()+172800000}}
}
export async function fixture(actors,options={}){
  const dir=mkdtempSync(join(tmpdir(),'sync-tls-'))
  const host=options.host??'127.0.0.1'
  const keyPath=join(dir,'key'),certPath=join(dir,'cert')
  execFileSync('openssl',['req','-x509','-newkey','ec','-pkeyopt','ec_paramgen_curve:prime256v1','-nodes',
    '-days','3','-subj','/CN=localhost','-addext','subjectAltName=IP:'+host,'-keyout',keyPath,'-out',certPath],{stdio:'ignore'})
  const ca=readFileSync(certPath)
  const store=options.store??await Rooms.open(join(dir,'data'),options.shards??2)
  const app=gateway({key:readFileSync(keyPath),cert:ca,entries:actors.map(a=>a.entry),store,...options})
  const port=await app.listen(0,host)
  return {app,dir,ca,store,url:'wss://'+host+':'+port,async close(){
    await app.stop();if(!options.store)await store.close();rmSync(dir,{recursive:true})
  }}
}
