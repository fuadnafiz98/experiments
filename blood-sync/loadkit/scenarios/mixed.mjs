// Reference multiplexed app. Requests explicitly carry one value per user.
export function create({p,shard,run}){
  function value(name,user,round){
    switch(name){
      case 'chat':return 'hi-'+user+'-'+round
      case 'document':return 'line-'+user+'-v'+(round+1)
      case 'game':return user%2?-1:1
      case 'cursor':return (user*31+round)%4096
      default:throw Error('unknown action')
    }
  }
  return {
    open:({index})=>({path:'/session',initial:JSON.stringify({run,first:shard.first,end:shard.end,
      batch:p.batch,channels:shard.channels,index})}),
    handshake:(c,raw)=>JSON.parse(raw).ready===c.index,
    encode:ctx=>({body:JSON.stringify({...ctx,values:Array.from({length:ctx.count},(_,i)=>value(ctx.name,ctx.first+i,ctx.round))})}),
    parse:(c,raw)=>JSON.parse(raw),
    verify(ctx,m){
      if(m.first!==ctx.first||m.results?.length!==ctx.count||m.step!==ctx.step)return false
      return m.results.every((v,i)=>{
        const x=value(ctx.name,ctx.first+i,ctx.round)
        return v===(ctx.name==='game'?x*(ctx.round+1):x)
      })
    }
  }
}
