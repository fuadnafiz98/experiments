import {test} from 'node:test'
import assert from 'node:assert/strict'
import {spawn} from 'node:child_process'
import {once} from 'node:events'
import {mkdtempSync,readFileSync,rmSync} from 'node:fs'
import {join} from 'node:path'
import {tmpdir} from 'node:os'
import {reference} from './reference.mjs'
test('separately launched workers agree on a common epoch and produce a complete merge',async t=>{
  const dir=mkdtempSync(join(tmpdir(),'loadkit-'))
  const app=reference(1000)
  t.after(()=>{app.close();rmSync(dir,{recursive:true})})
  app.server.listen(0,'127.0.0.1')
  await once(app.server,'listening')
  const env={...process.env,LOAD_ORIGIN:'http://127.0.0.1:'+app.server.address().port}
  async function cli(command,...extra){
    const c=spawn(process.execPath,['cli.mjs',command,'scenarios/http.json',dir,'two',...extra],
      {env,stdio:['ignore','ignore','inherit']})
    const [code]=await once(c,'close');assert.equal(code,0)
  }
  const start=String(Date.now()+1500)
  await Promise.all(['0','1'].map(i=>cli('worker',i,start)))
  await cli('merge')
  const result=JSON.parse(readFileSync(join(dir,'two-summary.json')))
  assert.equal(result.verifiedUsers,1000)
  assert.equal(result.phases[0].verified,2000)
  assert.equal(app.metrics().minVersion,2)
})
