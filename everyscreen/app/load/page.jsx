'use client'
import {useEffect,useState,useMemo} from 'react'
import './load.css'

function simulate(){
  const data=new Float64Array(300000)
  for(let i=0;i<data.length;i++) data[i]=Math.sin(i*.012)+Math.cos(i*.00041)+Math.sin(i*.003)
  return data
}
export default function Monitor(){
 const [samples,set]=useState(null)
 const [step,advance]=useState(0)
 useEffect(()=>set(simulate()),[])
 const series=useMemo(()=>{
   if(!samples)return []
   return Array.from({length:60},(_,j)=>{
     let total=0
     const points=[]
     for(let k=0;k<100;k++){
       let sum=0
       for(let i=0;i<50;i++)sum+=samples[j*5000+k*50+i]
       total+=Math.abs(sum)
       points.push(k*3+','+(54+sum*.31).toFixed(1))
     }
     return {points:points.join(' '),value:total.toFixed(0)}
   })
 },[samples])
 return <main data-step={samples?step:-1} className={'tone'+step%3}>
   <header><b>Signal / 60</b><button onClick={()=>advance(s=>s+1)}>Cycle {step} →</button></header>
   <h1>{['Throughput','Latency','Capacity'][step%3]}</h1>
   <p>300,000 observations · 60 channels</p>
   <section>{series.map(({value,points},i)=><article key={i}>
    <small>CH {String(i+1).padStart(2,'0')}</small><strong>{value}</strong>
    <svg viewBox="0 0 300 110"><polygon points={'0,110 '+points+' 300,110'} fill="currentColor" opacity=".16"/><polyline points={points} fill="none" stroke="currentColor" strokeWidth="4"/></svg>
   </article>)}</section>
 </main>
}
