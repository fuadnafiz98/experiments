import {readFileSync,realpathSync} from 'node:fs'
import assert from 'node:assert/strict'
const limit=Number(process.env.TARGET_MS??200)
assert.ok(Number.isFinite(limit)&&limit>0)
const files=process.argv.slice(2)
assert.ok(new Set(files.map(x=>realpathSync(x))).size>=3,'supply at least three distinct run files')
let kind
for(const file of files){
  const m=JSON.parse(readFileSync(file,'utf8').trim().split('\n').at(-1))
  const ws=!!m.scheduled
  const variant=ws?'websocket':'relay-'+JSON.stringify([m.transport??'tcp',m.pairs,m.reuse,!!m.direct,!!m.grouped,!!m.prime,!!m.keepSend,!!m.cacheTx,!!m.parallel,!!m.pin,!!m.defaultAck,!!m.warm])
  kind??=variant
  assert.equal(variant,kind,'mixed profiles')
  if(ws){
    assert.equal(m.passed,true)
    assert.equal(m.users,10000)
    assert.equal(m.stats.connections,10000)
    assert.equal(m.burstAck.count,1000)
    assert.equal(m.scheduled.count,100000)
    assert.equal(m.delivered,390000)
    assert.equal(m.reconnects,500)
    assert.equal(m.stats.noticeOverflow,0)
  }else{
    if(limit<=100){
      assert.equal(m.transport,'tcp')
      assert.equal(m.pairs,false)
      assert.equal(m.readerP95.length,10)
      assert(m.readerP95.every(x=>Number.isFinite(x)&&x>=0))
    }
    assert.equal(m.committed,m.warm?2000:1000)
    if(m.warm){
      assert.equal(m.firstBurst.deliveries,100000)
      const first=m.firstBurst.scheduledMs[1]
      assert(Number.isFinite(first)&&first>=0)
      console.log(file,'first burst',first,'ms',first<limit?'PASS':'MISS')
      if(first>=limit)process.exitCode=1
    }
    assert.equal(m.connections,100)
    assert.equal(m.readerConnections,9900)
    assert.equal(m.deliveries,100000)
  }
  const [p50,p95,p99]=ws?m.scheduled.ms:m.scheduledMs
  assert.ok([p50,p95,p99].every(Number.isFinite)&&0<=p50&&p50<=p95&&p95<=p99)
  console.log(file,kind,p95,'ms',p95<limit?'PASS':'MISS')
  if(p95>=limit)process.exitCode=1
}
