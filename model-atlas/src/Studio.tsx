import { useEffect, useRef, useState } from "react";
import type { Tile } from "./weights.ts";
import { sculpture } from "./fibers.ts";
import "./studio.css";

const forms=["Iris","Dunes","Coil"];
const descriptions=["Larger weights reach farther from the center.","Signed values lift or lower each line.","Larger weights curl farther from the axis."];

export default function Studio({tile,picker,model,notice,open,inspect}:{
  tile?:Tile; picker:React.ReactNode; model:string; notice:string; open:()=>void; inspect:()=>void;
}) {
  const [mode,change]=useState(0);
  const [row,setRow]=useState(0);
  const [column,pick]=useState(-1);
  const [playing,play]=useState(()=>!matchMedia("(prefers-reduced-motion: reduce)").matches);
  const [failed,fail]=useState(false);
  const host=useRef<HTMLDivElement>(null);
  const art=useRef<ReturnType<typeof sculpture>>(undefined);
  useEffect(()=>{
    if(!tile)return;
    const scene=sculpture(host.current!,tile,mode);
    art.current=scene;
    fail(!scene);
    return ()=>{scene?.dispose();art.current=undefined;};
  },[tile]);
  useEffect(()=>art.current?.update(row,mode),[tile,mode,row]);
  useEffect(()=>art.current?.play(playing),[tile,mode,playing]);
  useEffect(()=>art.current?.highlight(column),[tile,mode,column]);
  const weight=tile?.values[row*tile.columns+column];
  return <section className="studio" data-form={mode}>
    <div className="fibers" ref={host}/>
    <header>
      <strong><svg viewBox="-20 -20 40 40" width="38" height="38" fill="none" stroke="currentColor">
        {Array.from({length:10},(_,i)=><ellipse key={i} rx="18" ry="7" transform={`rotate(${i*18})`}/>)}
      </svg>Model Atlas</strong>
      <a href="#gallery">Gallery</a><a href="#guide">Guide</a>
      <button onClick={open}>Open model</button>
    </header>
    <div className="specimen"><span>{model}</span>{picker}</div>
    {(notice||failed||!tile)&&<p role="status">{notice||(failed?"This scene requires WebGL 2. Try Gallery.":"Reading weights…")}</p>}
    <div className="legend">
      <small>0{mode+1}　/　03</small>
      <h1>{forms[mode]}</h1>
      <p>{tile?.columns} weights in row {row}. {descriptions[mode]}</p>
      <button onClick={inspect}>Inspect matrix</button>
    </div>
    {tile&&<div className="probe">
      <label>Row {row}<input type="range" min="0" max={tile.rows-1} value={row} onChange={e=>setRow(+e.target.value)}/></label>
      <label>{column<0?"All lines":"Col "+column}<input type="range" min="-1" max={tile.columns-1} value={column} onChange={e=>pick(+e.target.value)}/></label>
      <output>{column>=0 && weight ? weight.value.toPrecision(7)+"  ·  "+weight.hex : "Drag to orbit  ·  Scroll to zoom"}</output>
    </div>}
    <nav>
      {forms.map((name,i)=><button key={name} aria-pressed={i===mode} onClick={()=>change(i)}>
        <svg width="32" height="32" viewBox="-18 -18 36 36" fill="none" stroke="currentColor">
        {Array.from({length:7},(_,k)=>i===0?<circle key={k} r={4+k*1.9}/>:i===1?
          <path key={k} d={`M-16 ${k*3-6} q8 -13 16 -4 t16 -4`}/>:
          <ellipse key={k} rx="6" ry="11" cx={k*3-9} transform="rotate(-35)"/>)}
        </svg>{name}</button>)}
      <button aria-label={playing?"Pause":"Play"} onClick={()=>play(!playing)}><svg viewBox="0 0 16 16" width="14" height="14" fill="currentColor"><path d={playing?"M3 2h3v12H3zM10 2h3v12h-3z":"M3 1l11 7-11 7z"}/></svg></button>
    </nav>
  </section>;
}
