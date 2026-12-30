export const packages=['ws@8']
export const confirms=true
export async function start(c){
  const lab=process.env.HOME+'/Developer/experiments/blood-sync/sync/adapters/lab/'
  const relay=process.env.FANOUT??process.env.HOME+'/.cache/blood-async/libraries/fanout'
  const server=await c.spawn('node',[process.env.LAB?process.env.LAB+'/edge/heavy-serve.mjs':lab+'edge/heavy-serve.mjs',relay],{CROWD:c.rooms+'x'+c.per,BEHIND_PROXY:'1',LIVE_MS:'40'})
  while(!server.lines.length)await c.pause(50)
  const {port,tokens}=JSON.parse(server.lines[0]);return {port,tokens}
}
export async function open({port,tokens},room,me,seen){
  const {WebSocket}=await import('ws'),{once}=await import('node:events'),i=+me.slice(1)
  const socket=new WebSocket(`ws://127.0.0.1:${port}/live`,{perMessageDeflate:false,headers:{authorization:'Bearer '+tokens.slice(i*43,i*43+43)}})
  const [first]=await once(socket,'message'),{room:name,g,early}=JSON.parse(first),waiting=new Map()
  if(early)socket.send(JSON.stringify({v:1,room:name,g,op:'early'}))
  socket.on('message',(data,binary)=>{
    if(binary)return seen(data.toString('utf8',8))
    const m=JSON.parse(data),w=waiting.get(m.id)
    if(w){waiting.delete(m.id);if(m.op==='ack')w.ok();else w.no(Error(m.error??m.op))}
  })
  return {edit:(id,text)=>new Promise((ok,no)=>{waiting.set(id,{ok,no});socket.send(JSON.stringify({v:1,room:name,g,op:'push',id,data:Buffer.from(text).toString('base64')}))})}
}
