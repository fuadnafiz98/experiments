import {test} from 'node:test'
import assert from 'node:assert/strict'
import {plan,partition,describe,execute,merge,quantile} from './engine.mjs'
import {setTimeout as sleep} from 'node:timers/promises'

const full=plan('scenarios/million.json')
const driver=request=>({request,metrics:()=>({target:'local',closed:0,opened:0,unexpected:0,sent:0,received:0})})
test('one million identities across 100 socket workers without overlaps',()=>{
  const p=plan('scenarios/blood-million.json')
  assert.equal(describe(p).sockets,1000000)
  let next=0
  for(let i=0;i<100;i++){
    const s=partition(p,i)
    assert.equal(s.first,next);assert.equal(s.channels,10000)
    next=s.end
  }
  assert.equal(next,1000000)
  assert.throws(()=>partition(p,100))
})
test('last user in a partial batch and unbalanced shards',()=>{
  const p={...full,users:1051,workers:3}
  assert.deepEqual([0,1,2].map(i=>partition(p,i).users),[300,400,351])
})
const cfg={...plan('scenarios/http.json'),duration:40,users:8,workers:2,timeoutMs:8,phases:[{name:'a',rounds:1,roundMs:40}]}
test('merge raw counts, reject duplicate, missing, mismatched and corrupt shards',async()=>{
  const start=Date.now()+30
  const rows=await Promise.all([0,1].map(i=>execute(cfg,partition(cfg,i),driver(async()=>true),start,'test')))
  assert.equal(merge(cfg,rows).passed,true)
  const slow=structuredClone(rows)
  slow[0].stats[0].scheduledLatency={200:4}
  assert.equal(merge({...cfg,maxScheduledP99Ms:50},slow).passed,false)
  assert.throws(()=>merge(cfg,[rows[0]]))
  assert.throws(()=>merge(cfg,[rows[0],rows[0]]))
  for(const key of ['target','run','start','hash'])assert.throws(()=>merge(cfg,[rows[0],{...rows[1],[key]:'wrong'}]))
  rows[0].stats[0].latency={}
  assert.throws(()=>merge(cfg,rows))
  assert.equal(quantile({1:99,300:1},.99),1)
  assert.equal(quantile({1:99,300:1},1),300)
})
test('errors and dropped offers cannot become successes',async()=>{
  const p={...cfg,workers:1,users:4}
  const bad=driver(async ctx=>{
    if(ctx.first===0)return true
    if(ctx.first===1)return false
    if(ctx.first===2)throw Error('offline')
    await sleep(20);return true
  })
  const r=await execute(p,partition(p,0),bad,Date.now()+20,'lost')
  const s=merge(p,[r])
  assert.equal(s.passed,false)
  assert.equal(s.errors,3)
  assert.equal(s.verifiedUsers,1)
  assert.equal(s.phases[0].timeouts,1)
  assert.equal(s.phases[0].invalid,1)
  assert.equal(s.phases[0].transportErrors,1)
  const overloaded={...p,timeoutMs:200,parallel:1,duration:1,phases:[{name:'a',roundMs:1,rounds:1}]}
  const result=await execute(overloaded,partition(overloaded,0),driver(async()=>{await sleep(30);return true}),Date.now()+5,'overload')
  assert.equal(result.stats[0].skipped,3)
  assert.equal(merge(overloaded,[result]).passed,false)
})
