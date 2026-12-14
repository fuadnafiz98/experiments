'use client'
import {useCart} from '../../cart'
export default function Add({item}){
 const {set}=useCart()
 return <button onClick={()=>set(old=>[...old,item])}>Add to bag</button>
}
