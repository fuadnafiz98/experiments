// Minimize by deleting contiguous chunks while preserving the original failure.
// The final pass tries each remaining item alone for removal.
export async function shrink(input,signature,run){
  if(!signature)throw Error('missing failure signature')
  let events=input.slice(),parts=2,attempts=0
  while(events.length){
    const size=Math.ceil(events.length/parts)
    let reduced=false
    for(let i=0;i<events.length;i+=size){
      const candidate=events.slice(0,i).concat(events.slice(i+size))
      attempts++
      if(await run(candidate)!==signature)continue
      events=candidate
      parts=Math.max(2,parts-1)
      reduced=true
      break
    }
    if(!reduced){
      if(size===1)break
      parts=Math.min(events.length,parts*2)
    }
  }
  if(await run(events)!==signature)throw Error('unstable reproduction')
  return {signature,original:input.length,events,attempts}
}
