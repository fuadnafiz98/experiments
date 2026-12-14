export const collection=Array.from({length:24},(_,i)=>({
 id:String(i+1),name:['Arc','Sol','Vale','Tide'][i%4]+' / '+String(i+1).padStart(2,'0'),price:30+5*i
}))
export function Print({id}){
 return <div className="print" style={{'--tone':Number(id)*53-30+'deg'}}/>
}
