'use client'
import {useCart} from '../cart'
import {useState} from 'react'
export default function Checkout(){
 const {items,set}=useCart()
 const [done,finish]=useState(false)
 return <section><h1>{done?'Order preview':'Checkout'}</h1>
 {done?<p>Demo complete · No payment taken</p>:<>
 <p>Studio pickup · ${items.reduce((n,x)=>n+x.price,0)}</p>
 <button disabled={!items.length} onClick={()=>{set([]);finish(true)}}>Confirm demo</button></>}</section>
}
