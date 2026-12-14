import test from 'node:test'
import assert from 'node:assert/strict'
import {discover,localURL,prepare} from '../lib/routes.mjs'
import {mkdtempSync,mkdirSync,writeFileSync,rmSync} from 'node:fs'
import {tmpdir} from 'node:os'
import {dirname,join} from 'node:path'

test('mixed src routers, route groups, catch-alls, slots and base path',t=>{
 const dir=mkdtempSync(join(tmpdir(),'everyscreen-'))
 t.after(()=>rmSync(dir,{recursive:true,force:true}))
 for(const path of ['src/app/(main)/page.tsx','src/app/(main)/news/[slug]/page.jsx',
   'src/app/shop/[[...parts]]/page.ts','src/app/shop/layout.tsx','src/app/feed/route.js',
   'src/app/@sidebar/page.tsx','src/app/_hidden/page.tsx','src/app/(.)edit/page.tsx',
   'src/pages/docs/index.js','src/pages/customer/[...id].tsx','src/pages/_app.tsx',
   'src/pages/api/order.js','src/pages/500.tsx','src/pages/types.d.ts']){
    mkdirSync(dirname(join(dir,path)),{recursive:true})
    writeFileSync(join(dir,path),'')
 }
 assert.deepEqual(discover(dir,'/portal'),['/portal/','/portal/customer/[...id]','/portal/docs','/portal/news/[slug]','/portal/shop/[[...parts]]'])
})
test('constrain user-selected development origins and reject unresolved paths',async()=>{
 for(const bad of ['file:///tmp/x','https://example.com','http://user@localhost'])assert.throws(()=>localURL(bad))
 for(const path of ['//example.com/test','/posts/[slug]','https://localhost'])await assert.rejects(prepare('http://localhost',[path]))
})
test('each read-only target is requested once and redirects are not followed',async t=>{
 const calls=[]
 t.mock.method(globalThis,'fetch',async(url,options)=>{
   calls.push(url.pathname)
   assert.equal(options.redirect,'manual')
   return url.pathname==='/login'?new Response(null,{status:302}):new Response('ok')
 })
 const result=await prepare('http://localhost',['/home','/home','/login'])
 assert.deepEqual(calls,['/home','/login'])
 assert.equal(result.routes.length,1)
 assert.deepEqual(result.errors,['/login HTTP 302'])
})
