import React, { useEffect, useRef, useState } from 'react'
import { createRoot } from 'react-dom/client'
import { Button } from '@workspace/ui/components/button'
import { Slider } from '@workspace/ui/components/slider'
import { DownloadIcon, ImageIcon } from '@workspace/ui/components/icons'
import './style.css'
import { scenes, renderer } from './studies.js'

function Playground(){
  const canvas=useRef(null)
  const paint=useRef(null)
  const [scene,select]=useState(0)
  const [playing,play]=useState(()=>!matchMedia('(prefers-reduced-motion: reduce)').matches)
  const [position,seek]=useState(2200)
  const [speed,rate]=useState(1)
  const [ink,dither]=useState(78)
  const [failed,fail]=useState(false)
  useEffect(()=>{
    try { paint.current=renderer(canvas.current) }
    catch(error){console.error(error);fail(true)}
  },[])
  useEffect(()=>{
    paint.current?.(scene,position/6000,ink/100)
  },[scene,position,ink])
  useEffect(()=>{
    if(!playing||failed)return
    let frame,last=performance.now()
    function tick(now){
      const dt=now-last
      if(dt>=30){
        seek(ms=>(ms+dt*speed)%6000)
        last=now
      }
      frame=requestAnimationFrame(tick)
    }
    frame=requestAnimationFrame(tick)
    return ()=>cancelAnimationFrame(frame)
  },[playing,speed,failed])
  function save(){
    const a=document.createElement('a')
    a.download=scenes[scene]+'.png'
    a.href=canvas.current.toDataURL()
    a.click()
  }
  return <main className="mx-auto max-w-7xl px-4 py-5 sm:px-10 sm:py-9">
    <header className="mb-6 flex items-center justify-between gap-2 sm:mb-10">
      <h1 className="text-2xl font-semibold tracking-tight text-title">Dither Garden</h1>
      <Button render={<a href="./garden.mp4" download/>} nativeButton={false}><DownloadIcon/>Download film</Button>
    </header>
    <div className="grid items-start gap-6 md:grid-cols-[1fr_240px] lg:gap-10">
      <section className="min-w-0">
        <div className="mb-4 flex items-center justify-between">
          <h2 className="text-lg font-semibold text-title">{scenes[scene]}</h2>
          <Button variant="secondary" onClick={save} disabled={failed}><ImageIcon/>Save frame</Button>
        </div>
        <div className="overflow-hidden rounded-xl ring-1 ring-border">
          <canvas hidden={failed} className="w-full" width="800" height="450" ref={canvas} aria-label={scenes[scene]}/>
          {failed&&<video controls src="./garden.mp4" className="w-full"/>}
        </div>
        {failed?<p>WebGL 2 is unavailable. Showing the film instead.</p>:
        <div className="mt-4 flex items-center gap-4">
          <Button className="w-16" onClick={()=>play(!playing)}>{playing?'Pause':'Play'}</Button>
          <Slider aria-label="Timeline" value={[Math.round(position)]} max={6000} onValueChange={([v])=>{play(false);seek(v)}}/>
          <span className="whitespace-nowrap text-muted-foreground tabular-nums">{(position/1000).toFixed(2)} / 6.00 s</span>
        </div>}
      </section>
      <aside className="grid gap-6">
        <section>
          <h2 className="mb-4 flex h-8 items-center text-lg font-semibold text-title">Studies</h2>
          <div className="grid grid-cols-3 gap-2 md:grid-cols-1">
            {scenes.map((name,i)=><Button key={name} disabled={failed} aria-pressed={i===scene} variant={i===scene?'secondary':'ghost'}
              className="h-auto flex-col gap-2 p-2 md:flex-row md:justify-start md:gap-4"
              onClick={()=>{select(i);seek([2200,0,720][i])}}>
              <img src={'./'+i+'.png'} alt="" className="w-full rounded-lg md:w-24"/>{name}
            </Button>)}
          </div>
        </section>
        {!failed&&<>
          <section>
            <h3 className="mb-3">Playback speed</h3>
            <div className="flex gap-2">{[.5,1,1.5,2].map(n=><Button className="flex-1" key={n} aria-pressed={n===speed} variant={speed===n?'default':'secondary'} onClick={()=>rate(n)}>{n}×</Button>)}</div>
          </section>
          <section>
            <div className="mb-3 flex justify-between"><h3>Dither</h3><span className="text-muted-foreground">{ink}%</span></div>
            <Slider aria-label="Dither" value={[ink]} onValueChange={([n])=>dither(n)}/>
          </section>
          <Button variant="secondary" onClick={()=>{seek(0);rate(1);dither(78);play(true)}}>Restart study</Button>
        </>}
      </aside>
    </div>
  </main>
}
createRoot(document.getElementById('root')).render(<Playground/>)
