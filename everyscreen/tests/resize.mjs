import {launch,attach} from '../lib/viewer.mjs'
import {createServer} from 'node:http'
import {once} from 'node:events'
const server=createServer((req,res)=>{
 res.setHeader('content-type','text/html')
 res.end(`<button onclick="this.textContent=Number(this.textContent)+1">0</button><p></p><script>
 const q=matchMedia('(min-width:900px)')
 function update(){document.querySelector('p').textContent=q.matches?'wide':'small'}
 q.addEventListener('change',update);update()
 </script>`)
}).listen(0,'127.0.0.1')
await once(server,'listening')
const b=await launch(true)
try{
 const page=await b.newPage()
 await attach(page,'http://127.0.0.1:'+server.address().port)
 const check=(count,label)=>page.waitForFunction(([count,label])=>{
 const frames=[...document.querySelectorAll('iframe')]
 return frames.length===100 && frames.every(f=>f.contentDocument.querySelector('p')?.textContent===label&&f.contentDocument.querySelector('button').textContent===count)
 },[count,label])
 await check('0','small')
 await page.locator('iframe').nth(1).contentFrame().locator('button').click()
 await check('1','small')
 await page.selectOption('[name=size]','41')
 await check('1','wide')
 await page.selectOption('[name=size]','7')
 await check('1','small')
 console.log('100 mirrors verified across live breakpoint switches')
}finally{await b.close();server.close()}
