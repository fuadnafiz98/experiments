export const tickets=Array.from({length:90},(_,i)=>({
 id:String(i+101),title:['Export delay','Billing sync','Login issue','Plan change','Missing receipt'][i%5],
 team:['Platform','Support','Finance'][i%3],urgent:i%4===0
}))
