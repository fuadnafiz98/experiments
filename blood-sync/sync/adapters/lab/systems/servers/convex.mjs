import {execFile} from 'node:child_process'
import {promisify} from 'node:util'
export const packages=['convex@1.52.0']
const image='ghcr.io/convex/convex-backend@sha256:3556a7d15dfd037b0c82c2dba3f4d7103eb800a1d11de4112a5460f336f8a06b'
export async function start(c){
  const port=c.freePort(),url=`http://127.0.0.1:${port}`
  const box=await c.docker(image,{ports:{[port]:3210},env:{DISABLE_BEACON:'true',CONVEX_CLOUD_ORIGIN:url}})
  await c.answers(url+'/version')
  const key=(await box.exec('./generate_admin_key.sh')).stdout.trim().split('\n').pop()
  await promisify(execFile)('npx',['convex','deploy','--typecheck','disable','--codegen','disable'],{cwd:c.home,env:{...process.env,CONVEX_SELF_HOSTED_URL:url,CONVEX_SELF_HOSTED_ADMIN_KEY:key}})
  return {url}
}
export async function open({url},room,me,seen){
  const {ConvexClient}=await import('convex/browser'),{anyApi}=await import('convex/server')
  const client=new ConvexClient(url)
  await new Promise((ok,no)=>client.onUpdate(anyApi.edits.latest,{room},rows=>{rows.forEach(r=>seen(r.text));ok()},no))
  return {edit:(id,text)=>client.mutation(anyApi.edits.add,{id,room,text})}
}
