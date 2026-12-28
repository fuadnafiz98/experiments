import {strict as assert} from 'node:assert'
import {mkdtemp,rm} from 'node:fs/promises'
import {tmpdir} from 'node:os'
import {join} from 'node:path'
import {Rooms} from '../rooms.mjs'
import {random} from './random.mjs'

// Real process crashes. Only the workload and injection targets are seeded.
// OS scheduling decides how many transactions have committed at each kill.
const rounds=Number(process.argv[2]??20),seed=Number(process.argv[3]??175)
assert.ok(Number.isInteger(rounds)&&rounds>=1&&rounds<=256)
const pick=random(seed),dir=await mkdtemp(join(tmpdir(),'blood-crash-'))
const name='crash-room',path=join(dir,'rooms'),expected=[]
let db
const result={rounds,seed,groups:0,acknowledgedBeforeCrash:0,indeterminate:0,alreadyDurable:0,insertedOnRetry:0}
async function verify(){
  let cursor=0n
  do{
    const page=await db.pull(name,cursor)
    assert.equal(page.head,BigInt(expected.length))
    for(const delta of page.deltas)assert.deepEqual(delta,expected[Number(cursor++)])
    assert.equal(cursor,page.next)
  }while(cursor<BigInt(expected.length))
}
try{
  db=await Rooms.open(path,1)
  const generations=db.generations
  for(let r=0;r<rounds;r++){
    const worker=db.shards[0],target=1+pick(18),width=2+pick(6)
    const groups=Array.from({length:32},(_,g)=>Array.from({length:width},(_,n)=>{
      const key=[r,g,n].join('-')
      return [key,Buffer.from(key+'/'+'z'.repeat(pick(256)))]
    }))
    result.groups+=groups.length
    const base=expected.length
    const settled=await Promise.allSettled(groups.map(async(group,g)=>{
      const acks=await db.append(name,group)
      if(g===target)worker.proc.kill('SIGKILL')
      return acks
    }))
    assert.equal(settled[target].status,'fulfilled')
    await worker.closed
    assert.equal(worker.proc.signalCode,'SIGKILL')
    await db.close()
    db=await Rooms.open(path)
    assert.deepEqual(db.generations,generations)
    const recovered=await db.pull(name,BigInt(base))
    const count=Number(recovered.head)-base
    assert.equal(count%width,0,'partial transaction survived')
    assert.ok(count>=0&&count<=groups.length*width)
    for(const [g,item] of settled.entries()){
      const offset=g*width
      if(item.status==='fulfilled'){
        assert.ok(offset+width<=count,'acknowledged transaction missing')
        assert.deepEqual(item.value,groups[g].map((_,n)=>({seq:BigInt(base+offset+n+1),replayed:false})))
        result.acknowledgedBeforeCrash+=width
      }else{
        result.indeterminate+=width
        if(offset<count)result.alreadyDurable+=width
        else result.insertedOnRetry+=width
      }
      const replay=await db.append(name,groups[g])
      assert.deepEqual(replay,groups[g].map((_,n)=>({seq:BigInt(base+offset+n+1),replayed:offset<count})))
      expected.push(...groups[g].map(([,buf])=>buf))
    }
    await verify()
  }
  await db.close()
  db=await Rooms.open(path)
  await verify()
  console.log(JSON.stringify({...result,finalEntries:expected.length}))
}finally{await db?.close();await rm(dir,{recursive:true,force:true})}
