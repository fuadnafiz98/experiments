import {tickets} from '../data'
export default function Report(){
 return <section><h1>Weekly report</h1><h2>{tickets.length} incoming</h2>
 <p>Urgent · {tickets.filter(t=>t.urgent).length}</p>
 <div className="bars">{[9,15,12,23,11,7,13].map((n,i)=><div key={i} style={{height:n*4+'%'}}>{n}</div>)}</div></section>
}
