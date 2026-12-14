import {existsSync,readdirSync} from 'node:fs'
import {join} from 'node:path'

// Read paths only. Never load a target project's Next config or import its source.
export function discover(project,basePath=''){
 const paths=new Set()
 for(const router of ['app','pages']){
   const dir=[join(project,router),join(project,'src',router)].find(existsSync)
   if(!dir)continue
   function walk(folder,segments){
     for(const entry of readdirSync(folder,{withFileTypes:true})){
       const name=entry.name
       if(name.startsWith('.') || name.startsWith('_'))continue
       if(entry.isDirectory()){
         if(router==='pages'&&!segments.length&&name==='api')continue
         if(router==='app' && (name.startsWith('@')||/^\(\.+\)/.test(name)))continue
         const group=router==='app'&&/^\(.+\)$/.test(name)
         walk(join(folder,name),group?segments:[...segments,name])
       }else if(entry.isFile()&&/\.(?:[jt]sx?|mdx)$/.test(name)&&!name.endsWith('.d.ts')){
         const file=name.slice(0,name.lastIndexOf('.'))
         if(router==='app'&&file!=='page')continue
         if(router==='pages'&&['404','500'].includes(file))continue
         const parts=router==='pages'&&file!=='index'?[...segments,file]:segments
         paths.add(basePath.replace(/\/$/,'')+'/'+parts.join('/'))
       }
     }
   }
   walk(dir,[])
 }
 return [...paths].sort()
}

export function localURL(raw){
 const url=new URL(raw)
 if(!['http:','https:'].includes(url.protocol)||!['127.0.0.1','localhost','[::1]'].includes(url.hostname)||url.username||url.password)
   throw Error('Use an HTTP(S) URL on localhost, 127.0.0.1 or [::1].')
 return url
}

export async function prepare(origin,paths){
 const start=performance.now()
 const pending=[...new Set(paths)].map(path=>{
   const url=new URL(path,origin)
   if(!path.startsWith('/')||url.origin!==origin||path.includes('['))throw Error('Provide a concrete same-origin path: '+path)
   return url
 })
 const routes=[],errors=[]
 // Bound development compilation concurrency and discard responses.
 async function worker(){
   while(pending.length){
     const url=pending.shift()
     try{
       const res=await fetch(url,{redirect:'manual',signal:AbortSignal.timeout(120000)})
       if(res.body)for await(const _ of res.body){} // finish streamed HTML
       if(!res.ok)throw Error('HTTP '+res.status)
       routes.push({path:url.pathname,elapsedMs:Math.round(performance.now()-start)})
     }catch(e){errors.push(url.pathname+' '+e.message)}
   }
 }
 await Promise.all(Array.from({length:Math.min(10,pending.length)},worker))
 return {routes,errors}
}
