import {chromium} from 'playwright-core'
import {readFileSync} from 'node:fs'
const html=readFileSync('public/everyscreen.html','utf8')
for(const mode of ['live','mirror','visible']){
 const browser=await chromium.launch({executablePath:process.env.CHROME||'/usr/bin/chromium'})
 try{
 const page=await browser.newPage()
 page.on('pageerror',console.error)
 const session=await page.context().newCDPSession(page)
 const system=await browser.newBrowserCDPSession()
 async function metrics(){
   const {processInfo}=await system.send('SystemInfo.getProcessInfo')
   let cpu=0,pss=0
   for(const p of processInfo){
     cpu+=p.cpuTime
     try{pss+=Number(readFileSync('/proc/'+p.id+'/smaps_rollup','utf8').match(/^Pss:\s+(\d+)/m)[1])}catch{}
   }
   const {metrics}=await session.send('Performance.getMetrics')
   return {cpu,pssMB:Math.round(pss/1024),heapMB:Math.round(metrics.find(x=>x.name==='JSHeapUsedSize').value/1048576)}
 }
 await session.send('Performance.enable')
 // Use identical card sizes and zoom for the fully hydrated comparison.
 await page.route('**/everyscreen.html*',route=>route.fulfill({contentType:'text/html',body:mode!=='live'?html:
 html.split('let cleanup=')[0]+'for(const dims of presets)create(dims,true).src=url.href;live.src=url.href;resize()</script>'}))
 const initial=await metrics()
 const start=performance.now()
 await page.goto('http://127.0.0.1:3000/everyscreen.html?mode='+mode)
 const check=n=>page.waitForFunction(([n,visible])=>{
   const frames=[...document.querySelectorAll('iframe')]
   return (visible ? frames.length>1 : frames.length===50) && frames.every(f=>f.contentDocument?.querySelector('header button')?.textContent==='Saved · '+n)
 },[n,mode==="visible"],{timeout:10000})
 await check(0)
 console.log(mode,"initial DOM ms",Math.round(performance.now()-start))
 await page.locator('article').last().scrollIntoViewIfNeeded()
 await page.waitForTimeout(300)
 await check(0)
 console.log(mode,"frames",await page.locator("iframe").count())
 if(mode==='mirror'){
   const widths=await page.evaluate(()=>[...document.querySelectorAll('iframe')].map(f=>f.contentWindow.innerWidth))
   if(widths[0]!==390||widths[1]!==320||widths.at(-1)!==2560)throw Error(widths)
 }
 await page.waitForTimeout(1000)
 await session.send('HeapProfiler.collectGarbage')
 const ready=await metrics()
 console.log(mode,{loadCPU:ready.cpu-initial.cpu,...ready})
 const clicks=performance.now()
 for(let i=1;i<=5;i++){
   await page.evaluate(all=>{
     const frames=[...document.querySelectorAll('iframe')]
     for(const f of all?frames:[frames[1]])f.contentDocument.querySelector('header button').click()
   },mode==='live')
   await check(i)
 }
 console.log(mode,{clickMs:Math.round(performance.now()-clicks),clickCPU:(await metrics()).cpu-ready.cpu})
 }finally{await browser.close()}
}
