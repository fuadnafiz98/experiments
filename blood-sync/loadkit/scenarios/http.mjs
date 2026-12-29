export function create({run}){
  return {
    encode(ctx){
      return {method:'POST',path:'/actions',headers:{'content-type':'application/json'},
        body:JSON.stringify({run,id:ctx.id,user:ctx.first,action:ctx.name,step:ctx.step})}
    },
    verify(ctx,{status,body}){
      if(status!==200)return false
      const m=JSON.parse(body)
      return m.id===ctx.id&&m.user===ctx.first&&m.version===ctx.step+1
    }
  }
}
