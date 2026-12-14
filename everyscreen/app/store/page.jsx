import Link from 'next/link'
import {collection,Print} from './catalog'
export default function Gallery(){
 return <section><h1>Studio prints</h1><p>Edition 01 · 24 works on paper</p>
  <div className="shelf">{collection.map(({id,name,price})=>
   <Link href={'/store/item/'+id} key={id}><Print id={id}/>{name} · ${price}</Link>)}</div>
 </section>
}
