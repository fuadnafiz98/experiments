'use client'
import Link from 'next/link'
import {createContext,useState,useContext} from 'react'
import './store.css'
const Cart=createContext(null)
export const useCart=()=>useContext(Cart)
export default function Store({children}){
 const [items,set]=useState([])
 return <Cart.Provider value={{items,set}}>
  <main className="store"><header><Link href="/store">FORMA®</Link><Link href="/store/bag">Bag ({items.length})</Link></header>
   {children}
  </main>
 </Cart.Provider>
}
