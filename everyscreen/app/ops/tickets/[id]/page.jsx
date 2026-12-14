import {tickets} from '../../data'
import {notFound} from 'next/navigation'
import Assign from './assign'
export default async function Ticket({params}){
 const {id}=await params
 const t=tickets.find(x=>x.id===id)
 if(!t)notFound()
 return <section><h1>{t.title}</h1><p>#{id} · {t.team}</p><Assign/>
 <h2>Activity</h2>{['Escalated to team','Priority reviewed','Request created'].map((x,i)=><div className="row" key={x}>{i+1}h ago · {x}</div>)}</section>
}
