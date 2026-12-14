'use client'
import Link from 'next/link'
import {useCart} from '../cart'
export default function Bag(){
 const {items,set}=useCart()
 return <section><h1>Your bag</h1>
 {items.map((item,i)=><p key={i}>{item.name} · ${item.price} <button onClick={()=>set(items.filter((_,k)=>k!==i))}>Remove</button></p>)}
 <h2>Total ${items.reduce((sum,item)=>sum+item.price,0)}</h2>
 {!!items.length&&<Link className="buy" href="/store/checkout">Checkout</Link>}</section>
}
