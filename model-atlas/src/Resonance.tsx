import { useEffect, useRef, useState } from "react";
import { Input } from "@workspace/ui/components/input";
import { Button } from "@workspace/ui/components/button";
import type { Tensor } from "./safetensors.ts";
import { readTile, type Tile } from "./weights.ts";
import "./resonance.css";

type Pair = { a:number; b:number; product:number; index:number };
type Scan = { key:string; pairs:Pair[]; error?:string };
type Props = { tensor:Tensor; reader:Worker|null; demo?:string; picker:React.ReactNode };
let sequence = 0;
const tint = (p:Pair) => p.product===0 ? "#a290cf" : p.product>0 ? "#68ffda" : "#ff806b";
const fmt = (v:number) => (v>0?"+":"")+Number(v.toPrecision(6));
const scoreText = (score:number|null) => score===null ? "Undefined" : score.toFixed(5);

function similarity(pairs:Pair[], muted:Set<number>) {
  let dot=0, aa=0, bb=0;
  for(const p of pairs) {
    if(muted.has(p.index)) continue;
    dot+=p.product;
    aa+=p.a*p.a;
    bb+=p.b*p.b;
  }
  return aa && bb ? Math.max(-1,Math.min(1,dot/Math.sqrt(aa*bb))) : null;
}

function Loom({pairs,focus,muted,pick,running,a,b}:{
  pairs:Pair[]; focus:number; muted:Set<number>; pick:(i:number)=>void;
  running:boolean; a:number; b:number;
}) {
  const ref=useRef<HTMLCanvasElement>(null);
  const phase=useRef(0);
  useEffect(()=>{
    const canvas=ref.current!;
    const c=canvas.getContext("2d")!;
    const tau=Math.PI*2;
    const max=Math.max(1e-30,...pairs.flatMap(p=>[Math.abs(p.a),Math.abs(p.b)]));
    const peak=Math.max(1e-60,...pairs.map(p=>Math.abs(p.product)));
    const tracks=pairs.map(p=>({
      p,angle:tau*p.index/pairs.length,ra:133+52*p.a/max,rb:133+52*p.b/max,
      strength:Math.sqrt(Math.abs(p.product)/peak)
    }));
    let frame=0,last=0,scale=1,cx=0,cy=0;
    let drag:{x:number;phase:number}|undefined;
    let moved=false;
    const ends:number[]=[];
    function render() {
      const w=canvas.clientWidth,h=canvas.clientHeight;
      if(!w||!h) return;
      const dpr=Math.min(2,devicePixelRatio);
      const width=Math.round(dpr*w),height=Math.round(dpr*h);
      if(canvas.width!==width||canvas.height!==height) {
        canvas.width=width; canvas.height=height;
      }
      c.resetTransform();
      c.clearRect(0,0,width,height);
      scale=Math.min(w/1120,h/478);
      cx=w/2; cy=h/2;
      c.setTransform(scale*dpr,0,0,scale*dpr,cx*dpr,cy*dpr);
      c.textBaseline="middle";
      c.textAlign="center";
      const t=phase.current;
      for(const side of [-1,1]) {
        c.save(); c.translate(side*304,0);
        const glow=c.createRadialGradient(0,0,32,0,0,245);
        glow.addColorStop(0,"#140e24");
        glow.addColorStop(.52,"#8d47ff31");
        glow.addColorStop(1,"#6134af00");
        c.fillStyle=glow;
        c.fillRect(-245,-245,490,490);
        for(const radius of [85,96,189,209,221]) {
          c.strokeStyle=radius===209?"#735e9a":"#49375d";
          c.lineWidth=.85;
          c.beginPath(); c.arc(0,0,radius,0,tau); c.stroke();
        }
        for(let i=0;i<120;i++) {
          const q=tau*i/120;
          const len=i%10===0?14:4;
          c.strokeStyle=i%10===0?"#d1b3ff":"#735e9a";
          c.beginPath();
          c.moveTo(209*Math.cos(q),209*Math.sin(q));
          c.lineTo((209-len)*Math.cos(q),(209-len)*Math.sin(q));
          c.stroke();
        }
        c.restore();
      }
      c.globalCompositeOperation="lighter";
      // Column order sets the angle. Endpoint radius encodes the signed value.
      function trace(i:number,highlight:boolean) {
        const {p,angle,ra,rb,strength}=tracks[i];
        const u=angle+t,v=angle-t*.72+.85;
        const x1=-304+ra*Math.cos(u),y1=ra*Math.sin(u);
        const x2=304-rb*Math.cos(v),y2=rb*Math.sin(v);
        const bend=136*Math.sin(angle*2+t)+48*Math.cos(angle*5-t);
        const twist=p.product<0?-1:1;
        ends[i*4]=x1; ends[i*4+1]=y1; ends[i*4+2]=x2; ends[i*4+3]=y2;
        if(muted.has(i)) return;
        c.beginPath();
        c.moveTo(x1,y1);
        c.bezierCurveTo(x1-125*Math.sin(u),y1+125*Math.cos(u),-212,bend,0,bend*.44*twist);
        c.bezierCurveTo(212,-bend*twist,x2+125*Math.sin(v),y2+125*Math.cos(v),x2,y2);
        c.strokeStyle=highlight?"#ffffff":tint(p);
        c.globalAlpha=highlight ? .93 : Math.min(.60,(.043+.2*strength)*Math.sqrt(768/pairs.length));
        c.lineWidth=highlight?1.65:.78;
        c.stroke();
        c.fillStyle=tint(p);
        c.globalAlpha=highlight?1:.42+strength*.58;
        const size=highlight?6:1.5+strength*2;
        c.fillRect(x1-size/2,y1-size/2,size,size);
        c.fillRect(x2-size/2,y2-size/2,size,size);
      }
      for(let i=0;i<tracks.length;i++) trace(i,false);
      c.globalAlpha=1;
      for(const side of [-1,1]) {
        c.save(); c.translate(304*side,0);
        for(let j=0;j<20;j++) {
          c.beginPath();
          c.strokeStyle=j%3?"#a382ff40":"#ae8bff70";
          c.lineWidth=.8;
          for(let k=0;k<=200;k++) {
            const q=k*tau/200;
            const radius=165+17*Math.sin(3*q+j*.14+t*side)+9*Math.cos(5*q-j*.2+t);
            c.lineTo(radius*Math.cos(q),radius*Math.sin(q));
          }
          c.stroke();
        }
        c.restore();
      }
      trace(focus,true);
      c.globalCompositeOperation="source-over"; c.globalAlpha=1;
      for(const side of [-1,1]) {
        const x=304*side;
        const shade=c.createRadialGradient(x,0,43,x,0,89);
        shade.addColorStop(0,"#100c20"); shade.addColorStop(1,"#100c2000");
        c.fillStyle=shade; c.fillRect(x-90,-90,180,180);
        c.fillStyle="#c8b7ef";c.font='15px "Maple Mono",monospace';
        c.fillText(side<0?"ROW A":"ROW B",x,-19);
        c.font='32px "Maple Mono",monospace';c.fillStyle="#f5f0ff";
        c.fillText(String(side<0?a:b),x,12,105);
      }
    }
    function tick(now:number) {
      if(!drag && now-last>=32) {
        if(last) phase.current+=Math.min(64,now-last)*.00022;
        last=now;render();
      }
      frame=requestAnimationFrame(tick);
    }
    const observer=new ResizeObserver(render);
    observer.observe(canvas);render();
    if(running) frame=requestAnimationFrame(tick);
    canvas.onpointerdown=e=>{
      drag={x:e.clientX,phase:phase.current}; moved=false;
      canvas.setPointerCapture(e.pointerId);
    };
    canvas.onpointermove=e=>{
      if(!drag) return;
      const delta=e.clientX-drag.x;
      if(Math.abs(delta)>3) moved=true;
      if(moved) {phase.current=drag.phase+delta*.011;render();}
    };
    canvas.onpointerup=e=>{
      drag=undefined;
      if(moved) return;
      const x=(e.offsetX-cx)/scale,y=(e.offsetY-cy)/scale;
      let nearest=-1,distance=30**2;
      for(let i=0;i<ends.length;i+=2) {
        const d=(ends[i]-x)**2+(ends[i+1]-y)**2;
        if(d<distance) {distance=d;nearest=Math.floor(i/4);}
      }
      if(nearest>=0) pick(nearest);
    };
    canvas.onpointercancel=()=>{drag=undefined;};
    return ()=>{
      cancelAnimationFrame(frame);observer.disconnect();
      canvas.onpointerdown=canvas.onpointerup=canvas.onpointermove=canvas.onpointercancel=null;
    };
  },[pairs,focus,muted,pick,running,a,b]);
  return <canvas ref={ref} aria-label="Row comparison. Drag to rotate. Select a dot to inspect a column." />;
}

export default function Resonance({tensor,reader,demo,picker}:Props) {
  const limit=reader?tensor.shape[0]:12;
  const [a,setA]=useState(0);
  const [b,setB]=useState(Math.min(1,limit-1));
  const [start,setStart]=useState(0);
  const [focus,pick]=useState(0);
  const [running,play]=useState(()=>!matchMedia("(prefers-reduced-motion: reduce)").matches);
  const [muted,setMuted]=useState(new Set<number>());
  const [scan,setScan]=useState<Scan>();
  const key=[a,b,start].join("/");
  useEffect(()=>{
    let live=true;
    const id="compare-"+ ++sequence;
    const first:number[]=[];
    function done(left:number[],right:number[]) {
      if(!live) return;
      const pairs=left.map((v,index)=>({a:v,b:right[index],product:v*right[index],index}));
      if(pairs.some(p=>!Number.isFinite(p.product))) {
        setScan({key,pairs:[],error:"A weight in this window is not finite. Choose another row or window."});
        return;
      }
      setScan({key,pairs});
      setMuted(new Set());
      pick(pairs.reduce((best,p)=>Math.abs(p.product)>Math.abs(best.product)?p:best).index);
    }
    function receive({data}:MessageEvent) {
      if(!live || data.id!==id) return;
      if(data.error) {setScan({key,pairs:[],error:data.error});return;}
      const values=(data.tile as Tile).values.map(cell=>cell.value);
      if(first.length) done(first,values);
      else {
        first.push(...values);
        reader!.postMessage({id,name:tensor.name,row:b,column:start,singleRow:true});
      }
    }
    if(reader) {
      reader.addEventListener("message",receive);
      reader.postMessage({id,name:tensor.name,row:a,column:start,singleRow:true});
    } else if(demo) {
      const file=new Blob([Uint8Array.from(atob(demo.split(",")[1]),c=>c.charCodeAt(0))]);
      const sample={...tensor,shape:[12,tensor.shape[1]],start:0,end:file.size};
      const read=async(row:number)=>(await readTile(file,{headerBytes:0,payloadBytes:file.size,tensors:[sample]},tensor.name,row,start,true)).values.map(cell=>cell.value);
      Promise.all([read(a),read(b)]).then(([left,right])=>done(left,right)).catch(error=>{
        if(live) setScan({key,pairs:[],error:String(error)});
      });
    }
    return ()=>{live=false;reader?.removeEventListener("message",receive);};
  },[key,a,b,start,tensor,reader,demo]);
  const pairs=scan?.pairs ?? [];
  const top=[...pairs].sort((x,y)=>Math.abs(y.product)-Math.abs(x.product)).slice(0,5);
  const current=pairs[focus];
  const base=similarity(pairs,new Set());
  const score=similarity(pairs,muted);
  return <section className="resonance">
    <div className="res-head">
      <div><h2>Resonance</h2><p>Compare two rows of the same matrix.</p></div>
      <div className="res-fields">
        <label>Matrix{picker}</label>
        {([["A",a,setA],["B",b,setB]] as const).map(([name,value,set])=>
          <label key={name}>Row {name}<Input type="number" min={0} max={limit-1} value={value}
            onChange={e=>set(Math.max(0,Math.min(limit-1,Math.trunc(+e.target.value))))}/></label>)}
      </div>
    </div>
    <div className="res-strip">
      <div><span className="res-positive">●</span> Same sign　 <span className="res-negative">●</span> Opposite signs</div>
      <div>Columns {start}–{Math.min(start+767,tensor.shape[1]-1)}
        {tensor.shape[1]>768 && <>
          <Button size="sm" variant="ghost" disabled={!start} onClick={()=>setStart(start-768)}>Previous</Button>
          <Button size="sm" variant="ghost" disabled={start+768>=tensor.shape[1]} onClick={()=>setStart(start+768)}>Next</Button>
        </>}
      </div>
    </div>
    {scan?.key!==key ? <p>Reading weights…</p> : scan.error ? <p role="alert">{scan.error}</p> : current && <>
      <div className="res-stage">
        <Loom pairs={pairs} focus={focus} muted={muted} pick={pick} running={running} a={a} b={b}/>
        <div className="res-score">
          <span>Cosine similarity</span>
          <strong>{scoreText(score)}</strong>
          {muted.size>0 && <small>Original {scoreText(base)} · {muted.size} muted</small>}
        </div>
        <div className="res-tools">
          <Button size="sm" variant="outline" onClick={()=>play(!running)}>{running?"Pause":"Resume"}</Button>
          <span>Drag to rotate · Select a dot</span>
        </div>
      </div>
      <div className="res-analysis">
        <div><h3>Largest absolute products</h3>
          <div className="res-ranks">{top.map(p=><Button key={p.index} variant={focus===p.index?"secondary":"ghost"}
            aria-pressed={p.index===focus} onClick={()=>pick(p.index)}>
            <span>Col {start+p.index}</span><b style={{color:tint(p)}}>{fmt(p.product)}</b>
          </Button>)}</div>
        </div>
        <div><h3>Column {start+focus} · A × B</h3>
          <div className="res-product">{fmt(current.a)} × {fmt(current.b)} = <b style={{color:tint(current)}}>{fmt(current.product)}</b></div>
          <div className="flex flex-wrap gap-2">
            <Button size="sm" onClick={()=>{const next=new Set(muted); if(!next.delete(focus)) next.add(focus); setMuted(next);}}>
              {muted.has(focus)?"Restore column":"Mute column"}</Button>
            <Button size="sm" variant="ghost" disabled={!muted.size} onClick={()=>setMuted(new Set())}>Reset all</Button>
          </div>
        </div>
      </div>
      <p className="res-note">Each strand pairs one column. White marks the selection. Muting removes it from both rows for this calculation. A score of +1 means the rows point in the same direction, 0 means perpendicular, and −1 means opposite.</p>
    </>}
  </section>;
}
