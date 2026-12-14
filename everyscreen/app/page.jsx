'use client'
import Link from 'next/link'
import {useState} from 'react'
import './style.css'

export default function Home(){
  const [count,set] = useState(0)
  return <main>
    <header><Link href="/details">Details</Link> <button onClick={()=>set(count+1)}>Saved · {count}</button></header>
    <h1>Color studies</h1>
    <section>{Array.from({length:24},(_,i)=>
      <article key={i}>
        <div style={{background:'linear-gradient(135deg, hsl('+ (i*37+12)+' 90% 60%), #312761)'}}/>
        <button onClick={()=>set(count+1)}>Save study {i+1}</button>
      </article>)}</section>
  </main>
}
