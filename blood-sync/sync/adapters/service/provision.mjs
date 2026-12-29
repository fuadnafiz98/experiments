import {randomBytes} from 'node:crypto'
import {mkdirSync,writeFileSync,readFileSync} from 'node:fs'
import {join,resolve} from 'node:path'
import {Rooms} from '../rooms.mjs'
import {digest,policy} from './gateway.mjs'

process.umask(0o077)
const [root,cert,key,users,number='2']=process.argv.slice(2)
if(!root||!cert||!key||!users)throw Error('Usage: node provision.mjs NEW_DIR CERT KEY USERS_JSON [SHARDS]')
const dir=resolve(root),directory=join(dir,'storage')
const entries=JSON.parse(readFileSync(users,'utf8'))
const credentials=entries.map(()=>randomBytes(32).toString('base64url'))
const access=entries.map(({tenant,user,device,rooms,write,expires},i)=>({
  tenant,user,device,rooms,write,expires,hash:digest(credentials[i])
}))
policy(access)
mkdirSync(dir,{mode:0o700})
const store=await Rooms.open(directory,Number(number))
const policyFile=join(dir,'policy.json'),metricsFile=join(dir,'metrics.token')
const put=(path,text)=>writeFileSync(path,text,{flag:'wx',mode:0o600})
try{
  put(policyFile,JSON.stringify(access,null,2))
  put(metricsFile,randomBytes(32).toString('base64url'))
  put(join(dir,'enrollment.json'),JSON.stringify(access.map((a,i)=>({
    tenant:a.tenant,user:a.user,device:a.device,token:credentials[i]
  })),null,2))
  put(join(dir,'server.json'),JSON.stringify({
    backend:'sqlite',directory,generations:store.generations,host:'127.0.0.1',port:8443,
    policyFile,certFile:resolve(cert),keyFile:resolve(key),metricsFile
  },null,2))
}finally{await store.close()}
