import test from 'node:test'
import assert from 'node:assert/strict'
import {spawnSync} from 'node:child_process'
import {mkdtempSync,writeFileSync,rmSync} from 'node:fs'
import {tmpdir} from 'node:os'
import {join} from 'node:path'

const passing={transport:'tcp',pairs:false,committed:2000,connections:100,readerConnections:9900,
  deliveries:100000,scheduledMs:[45,99.99,130],readerP95:Array(10).fill(98),warm:true,
  firstBurst:{deliveries:100000,scheduledMs:[45,95,120]}}
function check(t,change={},reusePath=false){
  const dir=mkdtempSync(join(tmpdir(),'burst-gate-'))
  t.after(()=>rmSync(dir,{recursive:true}))
  const files=[0,1,2].map(i=>{
    const file=join(dir,String(i))
    writeFileSync(file,JSON.stringify({...passing,...(i===1?change:{})}))
    return file
  })
  if(reusePath)files[2]=files[0]
  return spawnSync(process.execPath,['gate.mjs',...files],{
    cwd:import.meta.dirname,env:{...process.env,TARGET_MS:'100'}
  }).status
}
test('accepts three complete trials below 100 ms',t=>assert.equal(check(t),0))
test('rejects a slow first burst',t=>assert.equal(check(t,{firstBurst:{...passing.firstBurst,scheduledMs:[45,101,130]}}),1))
test('rejects exactly 100 ms',t=>assert.equal(check(t,{scheduledMs:[50,100,150]}),1))
test('rejects missing receipts',t=>assert.equal(check(t,{committed:1999}),1))
test('rejects a short run',t=>assert.equal(check(t,{deliveries:99999}),1))
test('rejects mixed transports',t=>assert.equal(check(t,{transport:'unix'}),1))
test('rejects a reused path',t=>assert.equal(check(t,{},true),1))
