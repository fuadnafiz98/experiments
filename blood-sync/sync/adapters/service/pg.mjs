import pg from 'pg'
const valid=s=>typeof s==='string'&&/^[a-f0-9]{64}$/.test(s)

// Require a named synchronous replica on a fenced primary. Keep one ordered
// connection per owner. The external failover controller supplies the term.
export class Replicated {
  route(){return 0}
  healthy=false
  pending=0
  bytes=0
  chain=Promise.resolve()
  static async open(config,generation,term){
    const store=new Replicated()
    store.generations=[generation];store.term=String(term)
    const c=store.db=new pg.Client({...config,connectionTimeoutMillis:5000,query_timeout:10000})
    c.on('error',()=>{store.healthy=false})
    c.on('notice',n=>{
      // PostgreSQL may send a WARNING when a synchronous COMMIT was interrupted.
      if(n.severity==='WARNING')store.healthy=false
    })
    await c.connect()
    try{
      const lock=await c.query('SELECT pg_try_advisory_lock(3829217) AS ok')
      if(!lock.rows[0].ok)throw Error('owner exists')
      store.healthy=true
      await store.run(0,async()=>{
        // Force a replicated WAL record before serving any previously visible tail.
        await c.query('UPDATE sync_authority SET barrier=barrier+1 WHERE id=1')
      })
      return store
    }catch(e){await store.close();throw e}
  }
  async run(cost,fn){
    if(!this.healthy||this.pending>=256||this.bytes+cost>4194304)throw Error('unavailable')
    this.pending++;this.bytes+=cost
    const c=this.db
    const task=this.chain.then(async()=>{
      if(!this.healthy)throw Error('unavailable')
      let committing=false
      try{
        await c.query('BEGIN')
        await c.query("SET LOCAL synchronous_commit='remote_apply'")
        const auth=await c.query(`SELECT 1 FROM sync_authority
          WHERE id=1 AND generation=$1 AND term=$2 AND NOT pg_is_in_recovery()
          AND current_setting('fsync')='on'
          AND current_setting('synchronous_standby_names')='standby'
          AND EXISTS (SELECT 1 FROM pg_stat_replication WHERE application_name='standby'
              AND state='streaming' AND sync_state='sync') FOR SHARE`,[this.generations[0],this.term])
        if(!auth.rowCount)throw Error('no write authority')
        const value=await fn(c)
        committing=true
        await c.query('COMMIT')
        if(!this.healthy)throw Error('unknown commit')
        return value
      }catch(e){
        if(!committing)await c.query('ROLLBACK').catch(()=>{this.healthy=false})
        if(!['conflict','cursor ahead'].includes(e.message)){
          this.healthy=false
          c.end().catch(()=>{})
        }
        throw e
      }
    })
    this.chain=task.catch(()=>{})
    try{return await task}finally{this.pending--;this.bytes-=cost}
  }
  async append(room,entries){
    if(!valid(room)||entries.length<1||entries.length>256)throw Error('invalid group')
    const cost=entries.reduce((n,[k,b])=>{
      if(!valid(k)||!Buffer.isBuffer(b)||b.length>65536)throw Error('invalid group')
      return n+b.length
    },0)
    if(cost>1048576)throw Error('invalid group')
    return this.run(cost+entries.length*128,async c=>{
      await c.query('INSERT INTO sync_heads VALUES ($1,0) ON CONFLICT DO NOTHING',[room])
      const state=await c.query('SELECT head FROM sync_heads WHERE room=$1 FOR UPDATE',[room])
      let head=BigInt(state.rows[0].head)
      const receipts=[]
      for(const [request,body] of entries){
        const prior=await c.query('SELECT seq,body FROM sync_events WHERE room=$1 AND request=$2',[room,request])
        if(prior.rowCount){
          if(!prior.rows[0].body.equals(body))throw Error('conflict')
          receipts.push({seq:BigInt(prior.rows[0].seq),replayed:true})
        }else{
          head++
          await c.query('INSERT INTO sync_events VALUES ($1,$2,$3,$4)',[room,head,request,body])
          receipts.push({seq:head,replayed:false})
        }
      }
      await c.query('UPDATE sync_heads SET head=$2 WHERE room=$1',[room,head])
      return receipts
    })
  }
  async pull(room,after=0n){
    if(!valid(room)||after<0n||after>9223372036854775807n)throw Error('cursor ahead')
    return this.run(65549,async c=>{
      const state=await c.query('SELECT head FROM sync_heads WHERE room=$1',[room])
      const head=BigInt(state.rows[0]?.head??0)
      if(after>head)throw Error('cursor ahead')
      const rows=await c.query(`SELECT seq,body FROM (
        SELECT seq,body,sum(octet_length(body)+4) OVER (ORDER BY seq) AS used
        FROM (SELECT seq,body FROM sync_events WHERE room=$1 AND seq>$2 AND seq<=$3
              ORDER BY seq LIMIT 256) AS sample
        ) AS sized WHERE used<=65549 ORDER BY seq`,[room,after,head])
      let next=after
      for(const r of rows.rows)if(++next!==BigInt(r.seq))throw Error('log gap')
      if(next===after&&after<head)throw Error('log gap')
      return {head,next,deltas:rows.rows.map(r=>r.body)}
    })
  }
  async probe(){return this.run(0,async()=>{})}
  async close(){await this.chain;this.healthy=false;await this.db.end().catch(()=>{})}
}
