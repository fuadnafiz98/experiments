export function random(seed){
  if(!Number.isInteger(seed)||seed<1||seed>0xffffffff)throw Error('seed must be 1..4294967295')
  let x=seed
  return limit=>{
    x^=x<<13;x^=x>>>17;x^=x<<5
    return Math.floor((x>>>0)*limit/4294967296)
  }
}
