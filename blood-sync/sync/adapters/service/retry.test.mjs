import {execFileSync} from 'node:child_process'
import {strict as assert} from 'node:assert'
const text=execFileSync(process.execPath,['soak.mjs'],{encoding:'utf8',timeout:30000,
  env:{...process.env,CANARY_CONFIG:'',TEST_REFUSALS:'1',BURST:'1',USERS:'100',ROOMS:'10',
    SECONDS_TO_RUN:'3',SHAPE:'0',NET_LOSS:'0'}})
const m=JSON.parse(text.trim().split('\n').at(-1))
assert.equal(m.passed,true)
assert.equal(m.stats.rejected,10)
assert.equal(m.retries,10)
assert.equal(m.attempts,40)
assert.equal(m.ack,30)
assert.equal(m.delivered,300)
console.log('PASS 10 injected refusals, 10 retries, 30 receipts and 300 deliveries')
