import { useState, useLayoutEffect, useRef, useEffect } from 'react'
import { Users, Download, Undo2, Redo2, FileText } from 'lucide-react'
import * as Y from '../../sync/adapters/node_modules/yjs'
import { createReplica } from '../../browser/src/index'
import { useReplica } from '../../browser/src/react'
import { createArtwork, WIDTH, HEIGHT } from './art'
import type { Props } from './studio'
import type { Person } from './types'

const seed='Meet at the trailhead at 7 am. Follow the river through the pines until the path opens onto the lake.\n\nWhat to bring\n•  A sketchbook and a soft pencil\n•  A picnic for the dock\n•  A warm layer for sunset\n\nField observations\n'
function initial(){
  const doc=new Y.Doc()
  doc.clientID=1
  doc.getText('note').insert(0,seed)
  const update=Y.encodeStateAsUpdate(doc)
  doc.destroy()
  return update
}
function encode(data:Uint8Array){return btoa(String.fromCharCode(...data))}
function decode(data:string){return Uint8Array.from(atob(data),c=>c.charCodeAt(0))}

function Cover(){
  const ref=useRef<HTMLCanvasElement>(null)
  useLayoutEffect(()=>{
    const ctx=ref.current!.getContext('2d')!,image=ctx.createImageData(WIDTH,HEIGHT)
    createArtwork().forEach((v,i)=>image.data.set([v>>16,v>>8&255,v&255,255],i*4))
    ctx.putImageData(image,0,0)
  },[])
  return <canvas className="cover" ref={ref} width={WIDTH} height={HEIGHT}/>
}

export default function Notes({me,room,control}:Props){
  const area=useRef<HTMLTextAreaElement>(null)
  const [people,setPeople]=useState<Person[]>([])
  const [problem,warn]=useState('')
  const [content,show]=useState(seed)
  const [session]=useState(()=>{
    const doc=new Y.Doc(),text=doc.getText('note')
    const visitors=new Map<string,Person&{at:number}>()
    const base=initial()
    Y.applyUpdate(doc,base)
    const undo=new Y.UndoManager(text,{trackedOrigins:new Set(['input'])})
    const replica=createReplica<Uint8Array,{update:string}>({
      endpoint:'/notes',room,key:me.id+'-v1',initial:base,
      reduce:(state,a)=>Y.mergeUpdates([state,decode(a.update)]),
      presence:value=>{
        const visitor=value as Person
        if(visitor.id!==me.id)visitors.set(visitor.id,{...visitor,at:Date.now()})
      }
    })
    return {doc,text,replica,undo,visitors}
  })
  const {doc,text,replica,undo,visitors}=session
  const {value,status,pending}=useReplica(replica)
  useEffect(()=>control({pause:replica.pause,resume:replica.resume,status,pending}),[status,pending])
  useEffect(()=>{
    void replica.start()
    const tick=()=>{
      replica.live({...me,x:null,y:null})
      for(const [key,p] of visitors)if(Date.now()-p.at>5500)visitors.delete(key)
      setPeople(Array.from(visitors.values()))
    }
    const timer=setInterval(tick,1400)
    function save(data:Uint8Array,origin:unknown){
      if(origin==='remote')return
      if(data.length>24000){warn('Edit too large. Download your draft before reloading.');return}
      void replica.send({update:encode(data)}).catch(()=>warn('Unable to queue this edit. Download your draft before reloading.'))
    }
    doc.on('update',save)
    return ()=>{clearInterval(timer);replica.stop();undo.destroy();doc.destroy()}
  },[session])
  function renderText(){
    const next=text.toString()
    if(area.current!.value!==next)area.current!.value=next
    show(next)
  }
  useLayoutEffect(()=>{
    const el=area.current!
    const range=[el.selectionStart,el.selectionEnd].map(i=>Y.createRelativePositionFromTypeIndex(text,i))
    Y.applyUpdate(doc,value,'remote')
    renderText()
    const [a,b]=range.map(r=>Y.createAbsolutePositionFromRelativePosition(r,doc)?.index??0)
    el.setSelectionRange(a,b)
  },[value])
  function input(){
    const before=text.toString(),next=area.current!.value
    let l=0,r=0
    while(l<before.length&&before[l]===next[l])l++
    if(l&&/[\uD800-\uDBFF]/.test(before[l-1]))l--
    while(r<Math.min(before.length,next.length)-l&&before[before.length-1-r]===next[next.length-1-r])r++
    if(r&&/[\uDC00-\uDFFF]/.test(before[before.length-r]))r--
    doc.transact(()=>{
      if(before.length-l-r)text.delete(l,before.length-l-r)
      if(next.length-l-r)text.insert(l,next.slice(l,next.length-r))
    },'input')
    show(next)
  }
  function history(redo:boolean){if(redo)undo.redo();else undo.undo();renderText()}
  function download(){
    const a=document.createElement('a')
    a.href=URL.createObjectURL(new Blob([content],{type:'text/plain'}))
    a.download='lakeside-notes.txt';a.click();setTimeout(()=>URL.revokeObjectURL(a.href),1000)
  }
  const enabled=['syncing','synced','offline'].includes(status)&&!problem
  return <main className="notes">
    <article><Cover/><section><small>FIELD NOTES &nbsp; / &nbsp; 01</small>
      <h1>Lakeside journal</h1>
      {problem&&<p role="alert">{problem}</p>}
      <textarea ref={area} aria-label="Journal" defaultValue={seed} disabled={!enabled} onChange={input}
        onKeyDown={e=>{if((e.metaKey||e.ctrlKey)&&e.key.toLowerCase()==='z'){e.preventDefault();history(e.shiftKey)}}}/>
    </section></article>
    <aside><div className="panel"><h3><Users/> In this journal</h3>
      {[me,...people].map(p=><div key={p.id} className="person"><b style={{background:p.color}}>{p.name[0]}</b>{p.name}{p===me&&<em>You</em>}</div>)}</div>
      <div className="panel"><h3><FileText/> Document</h3>
        <div className="info">Words <b>{content.trim().split(/\s+/).filter(Boolean).length}</b></div>
        <div className="info">Characters <b>{Array.from(content).length}</b></div>
        <div className="tools"><button disabled={!enabled||!undo.canUndo()} onClick={()=>history(false)}><Undo2/>Undo</button>
        <button disabled={!enabled||!undo.canRedo()} onClick={()=>history(true)}><Redo2/>Redo</button></div>
        <button className="download" onClick={download}><Download/>Download text</button>
      </div>
      <p className="hint">{status==='offline'?'You’re offline. Your edits will merge when you resume syncing.':'Use Copy link to invite someone to write with you.'}</p>
    </aside>
  </main>
}
