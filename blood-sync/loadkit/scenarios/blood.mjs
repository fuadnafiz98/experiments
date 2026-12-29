import {readFileSync} from 'node:fs'
export function create({p,shard,run}){
  const tokens=JSON.parse(readFileSync(process.env.LOAD_USERS))
  if(tokens.length!==shard.users)throw Error('supply only this shard of enrollment')
  const room=user=>'r'+Math.floor(user/p.roomSize)
  return {
    open(c){
      const actor=tokens[c.index]
      if(actor.user!=='u'+c.first)throw Error('wrong enrollment order')
      return {path:'/v1/'+room(c.first),headers:{Authorization:'Bearer '+actor.token}}
    },
    handshake(c,raw){
      const m=JSON.parse(raw)
      c.base={room:room(c.first),v:1,g:m.g}
      return m.op==='hello'&&m.v===1&&m.g&&m.room===c.base.room&&m.user==='u'+c.first
    },
    encode(ctx,c){
      const data=Buffer.from(JSON.stringify({user:ctx.first,kind:ctx.name,step:ctx.step,text:'hello'})).toString('base64')
      return {body:JSON.stringify({...c.base,op:'push',id:run+'_'+ctx.id,data})}
    },
    parse(c,raw){
      const m=JSON.parse(raw)
      if(m.g!==c.base.g||m.room!==c.base.room||m.v!==1)throw Error('binding')
      if(m.op==='event'||m.op==='changed')return null
      if(!m.id?.startsWith(run+'_'))throw Error('receipt')
      return {...m,id:m.id.slice(run.length+1)}
    },
    verify:(ctx,m)=>m.op==='ack'&&m.replayed===false&&BigInt(m.seq)>0n
  }
}
