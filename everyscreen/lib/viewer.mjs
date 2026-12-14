import {chromium} from 'playwright-core'
import {existsSync,readFileSync} from 'node:fs'
import {randomUUID} from 'node:crypto'
import {localURL} from './routes.mjs'

export async function launch(headless){
 const executablePath=process.env.CHROME || ['/usr/bin/chromium','/usr/bin/google-chrome',chromium.executablePath()].find(existsSync)
 return chromium.launch({headless,...(executablePath?{executablePath}:{channel:'chrome'})})
}

export async function attach(page,target,{zoom='60%',mode='eco',count=100}={}){
 const url=localURL(target)
 const viewer=new URL('/__everyscreen_'+randomUUID()+'.html',url)
 viewer.search=new URLSearchParams({path:url.pathname+url.search+url.hash,mode,zoom,count})
 // Only serve the viewer document in this browser session. Asset caching,
 // Next routing, same-origin cookies and Fast Refresh still use the real origin.
 const cdp=await page.context().newCDPSession(page)
 const body=readFileSync(new URL('../public/everyscreen.html',import.meta.url)).toString('base64')
 cdp.on('Fetch.requestPaused',e=>cdp.send('Fetch.fulfillRequest',{
   requestId:e.requestId,responseCode:200,body,
   responseHeaders:[{name:'Content-Type',value:'text/html; charset=utf-8'},{name:'Cache-Control',value:'no-store'}]
 }).catch(error=>{if(!page.isClosed())console.error(error.message)}))
 await cdp.send('Fetch.enable',{patterns:[{urlPattern:'*'+viewer.pathname+'*',resourceType:'Document'}]})
 await page.goto(viewer.href,{waitUntil:'domcontentloaded',timeout:120000})
 return viewer.href
}
