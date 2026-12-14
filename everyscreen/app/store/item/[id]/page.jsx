import {collection,Print} from '../../catalog'
import {notFound} from 'next/navigation'
import Add from './add'
export default async function Product({params}){
 const {id}=await params
 const item=collection.find(x=>x.id===id)
 if(!item)notFound()
 return <section><h1>{item.name}</h1><p>Giclée · 40 × 50 cm · ${item.price}</p><Add item={item}/><Print id={id}/></section>
}
