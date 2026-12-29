import {chromium} from 'playwright-core'
import {startServer} from './server.mjs'
import {mkdtemp,rm} from 'node:fs/promises'
import {tmpdir} from 'node:os'
import {join} from 'node:path'
import assert from 'node:assert/strict'
const dataDir=await mkdtemp(join(tmpdir(),'studio-'))
let server,browser
try{
  server=await startServer({host:'127.0.0.1',port:0,publicOrigin:null,dataDir})
  const base='http://127.0.0.1:'+server.port+'/studio.html?room=trial&mode='
  browser=await chromium.launch({executablePath:'/usr/bin/chromium',args:['--no-sandbox']})
  const pages=await Promise.all([{width:1440,height:900},{width:390,height:844}].map(viewport=>browser.newPage({viewport})))
  const [a,b]=pages
  const errors=[]
  for(const p of pages){
    p.setDefaultTimeout(9000)
    p.on('pageerror',e=>{errors.push(e.message);console.log(e.message)})
    p.on('console',m=>{if(m.type()==='error')console.log(m.text())})
  }
  const synced=p=>p.locator('[data-status=synced]').waitFor()
  const open=mode=>Promise.all(pages.map(async(p,i)=>{
    await p.goto(base+mode);await synced(p)
    await p.screenshot({path:'/tmp/'+mode+i+'.png',fullPage:true})
    assert.equal(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),true)
  }))
  await open('notes')
  const note=p=>p.getByLabel('Journal',{exact:true})
  const seed=await note(a).inputValue()
  await a.locator('[data-status]').click()
  await note(a).fill(seed.replace('the river','the winding river'))
  await note(b).fill(seed.replace('the river','the silver river'))
  await synced(b)
  await a.locator('[data-status=offline]').click()
  const merged=async p=>{
    await p.waitForFunction(()=>['winding','silver'].every(word=>document.querySelector('textarea').value.includes(word)))
    await synced(p)
  }
  await Promise.all(pages.map(merged))
  assert.equal(await note(a).inputValue(),await note(b).inputValue())
  await note(a).press('Control+End')
  await note(a).pressSequentially('First light.')
  await b.waitForFunction(()=>document.querySelector('textarea').value.endsWith('First light.'))
  await synced(a)
  await a.reload();await synced(a)
  assert.equal(await note(a).inputValue(),await note(b).inputValue())
  console.log('PASS concurrent offline inserts at the same offset, incremental typing and reload')
  await open('meadow')
  await Promise.all(pages.map(p=>p.locator('.plot').nth(7).click()))
  await Promise.all(pages.map(synced))
  await a.locator('.plot').nth(20).click()
  await b.locator('.plot').nth(21).click()
  await Promise.all(pages.map(p=>p.locator('[data-total="3"]').waitFor()))
  const board=p=>p.locator('.plot:disabled').evaluateAll(nodes=>nodes.map(x=>x.ariaLabel))
  assert.deepEqual(await board(a),await board(b))
  assert.equal((await board(a)).length,3)
  assert.deepEqual(errors,[])
  console.log('PASS concurrent first-claim race, two independent claims, desktop and mobile layouts')
}finally{
  await browser?.close();await server?.close();await rm(dataDir,{recursive:true,force:true})
}
