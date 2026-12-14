'use client'
import Link from 'next/link'
import {useState,useEffect} from 'react'
export default function Queue(){
 const [rows,set]=useState([])
 const [urgent,filter]=useState(false)
 useEffect(()=>{fetch('/ops/feed').then(r=>r.json()).then(set)},[])
 const list=rows.filter(x=>!urgent||x.urgent)
 return <section><h1>Inbox</h1><button onClick={()=>filter(!urgent)}>{urgent?'Show all':'Urgent only'}</button>
 <p>{list.length} requests</p>
 {list.map(t=><Link className="row" href={'/ops/tickets/'+t.id} key={t.id}>
 <small>{t.urgent?'🔴':'🔵'} #{t.id}</small><b>{t.title}</b><span>{t.team}</span></Link>)}</section>
}
