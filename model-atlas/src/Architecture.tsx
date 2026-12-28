import { useEffect, useMemo, useRef, useState } from "react";
import { Button } from "@workspace/ui/components/button";
import { groupTensors, human, type Group } from "./ModelInternals.tsx";
import type { Inventory, Tensor } from "./safetensors.ts";
import "./architecture.css";

type Props = {
  inventory: Inventory;
  source: string;
  demo: boolean;
  matrices: Tensor[];
  inspect: (name: string) => void;
};

type Point = [number, number];
const teal = "#72f6ff";
const gold = "#ffb663";
const tau = Math.PI * 2;

function mount(canvas: HTMLCanvasElement, groups: Group[], choose: (i: number) => void) {
  const ctx = canvas.getContext("2d")!;
  const reduced = matchMedia("(prefers-reduced-motion: reduce)").matches;
  const start = performance.now();
  let selected = 0;
  let gap = 0;
  let target = 0;
  let focus = 0;
  let angle = .62;
  let pitch = .32;
  let frame = 0;
  let pointer: {x:number; y:number; angle:number; pitch:number; moved:boolean} | undefined;
  let faces: Path2D[] = [];
  let scale = 1;
  let center: Point = [0,0];
  const visible = groups.length;
  const spacing = Math.min(54, 340 / Math.max(1,visible-1));
  function path(points: Point[], close = false) {
    const p = new Path2D();
    for (const [x,y] of points) p.lineTo(x,y);
    if(close) p.closePath();
    return p;
  }
  function line(points: Point[], color: string, width = 1) {
    ctx.strokeStyle = color;
    ctx.lineWidth = width;
    ctx.stroke(path(points));
  }
  function face(points: Point[], fill: string | CanvasGradient, edge: string, width = 1) {
    const p = path(points,true);
    ctx.fillStyle = fill;
    ctx.fill(p);
    ctx.strokeStyle = edge;
    ctx.lineWidth = width;
    ctx.stroke(p);
    return p;
  }
  function draw(now: number) {
    frame = 0;
    const {width:w,height:h} = canvas.getBoundingClientRect();
    if (!w || !h) return;
    const dpr = Math.min(devicePixelRatio,2);
    if (canvas.width!==Math.round(w*dpr) || canvas.height!==Math.round(h*dpr)) {
      canvas.width=Math.round(w*dpr);
      canvas.height=Math.round(h*dpr);
    }
    focus += (selected-focus)*(reduced ? 1 : .22);
    if(Math.abs(selected-focus)<.005) focus=selected;
    const intro = reduced ? 1 : 1 - (1-Math.min(1,Math.max(0,(now-start)/930)))**4;
    gap += (target-gap)*(reduced ? 1 : .15);
    if(Math.abs(target-gap)<.002) gap=target;
    const rotation = angle + (1-intro)*.55;
    const sin=Math.sin(rotation), cos=Math.cos(rotation);
    const depth = Math.sin(pitch);
    scale = Math.min(w/810,h/(730+120*gap+Math.max(0,depth-.34)*520));
    center=[w*.48,h*.485];
    ctx.resetTransform();
    ctx.clearRect(0,0,canvas.width,canvas.height);
    ctx.setTransform(scale*dpr,0,0,scale*dpr,center[0]*dpr,center[1]*dpr);
    const project = (x:number,z:number,y:number):Point => [x*cos-z*sin,y+(x*sin+z*cos)*depth];
    const step=spacing*(.6+.4*intro+.32*gap);
    const level=(i:number) => (i-(visible-1)/2)*step+(Math.max(-1,Math.min(1,i-focus))*(19+gap*15));
    const base=level(visible-1)+65;
    // The projected circular scale shares the stack's viewing angle.
    ctx.save();
    ctx.translate(0,base);
    ctx.scale(1,depth);
    for(const radius of [204,222,266,280,326,350]) {
      ctx.beginPath(); ctx.arc(0,0,radius,0,tau);
      ctx.strokeStyle=radius===280 ? "#51cbdc99" : "#43859770";
      ctx.lineWidth=radius===280 ? 3 : 1.5;
      ctx.stroke();
    }
    for(let i=0;i<180;i++) {
      const a=i*tau/180;
      const len=i%5===0 ? 21 : 8;
      line([[Math.cos(a)*303,Math.sin(a)*303],[Math.cos(a)*(303+len),Math.sin(a)*(303+len)]],"#75d9e68c",1.5);
    }
    ctx.restore();
    const corners:Point[]=[[-182,-172],[182,-172],[196,-158],[196,158],[182,172],[-182,172],[-196,158],[-196,-158]];
    for (const [x,z] of corners) {
      ctx.setLineDash([2,5]);
      line([project(x,z,level(0)-42),project(x,z,base)],"#8df6ff70");
      ctx.setLineDash([]);
    }
    faces=[];
    for(let i=visible-1;i>=0;i--) {
      const y=level(i);
      const group=groups[i];
      const active=i===selected;
      const tint=active ? gold : teal;
      const offset=-(50+32*gap)*Math.max(0,1-Math.abs(i-focus));
      const at=(x:number,z:number,dy=0):Point => {
        const [u,v]=project(x,z,y+dy);
        return [u+offset,v];
      };
      const top=corners.map(([x,z])=>at(x,z));
      const thickness=Math.min(active ? 12 : 7,step*.56);
      const gradient=ctx.createLinearGradient(-260,y-55,240,y+42);
      gradient.addColorStop(0,active?"#924219":"#0c526d");
      gradient.addColorStop(.48,active?"#391e15":"#031525");
      gradient.addColorStop(1,active?"#d66e28":"#137089");
      for(let j=0;j<top.length;j++) {
        const a=top[j], b=top[(j+1)%top.length];
        if(b[0]>a[0])continue;
        face([a,b,[b[0],b[1]+thickness],[a[0],a[1]+thickness]],gradient,tint+"88");
        for(let k=1;k<38;k++) {
          const u=a[0]+(b[0]-a[0])*k/38;
          const v=a[1]+(b[1]-a[1])*k/38;
          line([[u,v+1],[u,v+thickness]],k%4 ? tint+"55" : tint,1.3);
        }
      }
      ctx.shadowBlur=active?22:7;
      ctx.shadowColor=active?"#ff7b26":"#27dfff88";
      faces[i]=face(top,gradient,tint,active?2:1.2);
      ctx.shadowBlur=0;
      for(let n=0;n<3;n++) {
        const inset=1-.022*(n+1);
        line([...corners,corners[0]].map(([x,z])=>at(x*inset,z*inset)),tint+"65",.8);
      }
      // Each segment's area encodes its share of this group's stored bytes.
      let cursor=-172;
      for(const t of group.tensors.slice(0,128)) {
        const end=cursor+344*(t.end-t.start)/(group.bytes || 1);
        if(end-cursor>2) {
          const a=cursor+1,b=end-1;
          face([at(a,-147),at(b,-147),at(b,147),at(a,147)],tint+"14",tint+"af");
          for(let x=a+4;x<b;x+=6) line([at(x,-146),at(x,146)],tint+"40",.9);
          if(b-a>55) {
            const nx=Math.floor((b-a)/31);
            const dx=(b-a)/nx;
            for(let u=0;u<nx;u++) for(let v=0;v<8;v++) {
              const x=a+dx*u+3,z=-144+v*36;
              const brightness=(u*19+v*37+t.start)%13;
              face([at(x,z),at(x+dx-6,z),at(x+dx-6,z+30),at(x,z+30)],
                brightness<4 ? tint+"40" : "#03102088",tint+"55",.7);
            }
          }
          for(let z=-143;z<146;z+=9) line([at(a,z),at(b,z)],tint+"38");
        }
        cursor=end;
      }
      for(let j=0;j<top.length;j++) {
        const a=top[j], b=top[(j+1)%top.length];
        if(b[0]>a[0])continue;
        line([a,b],active?"#fff1c1":"#a8feff",active?2.4:1.35);
        ctx.fillStyle=tint;
        ctx.fillRect(a[0]-2,a[1]-2,4,4);
      }
    }
    const y=level(selected);
    const edge=Math.max(...corners.map(([x,z])=>project(x,z,0)[0]))-50-32*gap;
    const ly=y-54;
    line([[edge-6,y],[edge+28,y],[edge+82,ly],[381,ly]],gold,1.2);
    ctx.fillStyle=gold;
    ctx.beginPath();ctx.arc(edge-6,y,4,0,tau);ctx.fill();
    ctx.font='15px "Maple Mono",monospace';
    ctx.textAlign="right";
    ctx.fillText(groups[selected].name.toUpperCase(),381,ly-10,153);
    ctx.fillStyle="#c7e5ef";
    ctx.fillText(human(groups[selected].bytes),381,ly+21);
    if(intro<1 || gap!==target || focus!==selected) schedule();
  }
  function schedule() { if (!frame) frame=requestAnimationFrame(draw); }
  function down(e:PointerEvent) {
    canvas.setPointerCapture(e.pointerId);
    pointer={x:e.clientX,y:e.clientY,angle,pitch,moved:false};
  }
  function move(e:PointerEvent) {
    if (!pointer) return;
    const dx=e.clientX-pointer.x,dy=e.clientY-pointer.y;
    if(Math.hypot(dx,dy)>4) pointer.moved=true;
    if(!pointer.moved) return;
    angle=pointer.angle+dx*.008;
    pitch=Math.max(.08,Math.min(.86,pointer.pitch+dy*.004));
    schedule();
  }
  function up(e:PointerEvent) {
    if(pointer && !pointer.moved) {
      ctx.save();ctx.resetTransform();
      const index=faces.findIndex(p=>ctx.isPointInPath(p,(e.offsetX-center[0])/scale,(e.offsetY-center[1])/scale));
      ctx.restore();
      if(index>=0) choose(index);
    }
    pointer=undefined;
  }
  const observer=new ResizeObserver(schedule);
  observer.observe(canvas);
  canvas.onpointerdown=down;
  canvas.onpointermove=move;
  canvas.onpointerup=up;
  canvas.onpointercancel=()=>{pointer=undefined;};
  schedule();
  return {
    update(index:number, expanded:boolean) { selected=index; target=expanded?1:0; schedule(); },
    dispose() {
      observer.disconnect();
      cancelAnimationFrame(frame);
      canvas.onpointerdown=canvas.onpointermove=canvas.onpointerup=canvas.onpointercancel=null;
    }
  };
}

export function Architecture({inventory,source,demo,matrices,inspect}:Props) {
  const groups=useMemo(()=>groupTensors(inventory,demo),[inventory,demo]);
  const [groupIndex,setGroup]=useState(0);
  const [tensorIndex,setTensor]=useState<number | null>(null);
  const drilling=tensorIndex!==null;
  const parent=groups[groupIndex];
  const layers=useMemo(()=>drilling ? parent.tensors.map(t=>({
    name:t.name,tensors:[t],bytes:t.end-t.start,
  })) : groups,[drilling,parent,groups]);
  const index=tensorIndex ?? groupIndex;
  const choose=drilling ? setTensor : setGroup;
  const [expanded,expand]=useState(false);
  const canvas=useRef<HTMLCanvasElement>(null);
  const engine=useRef<ReturnType<typeof mount> | null>(null);
  const group=layers[index];
  const first=Math.floor(index/18)*18;
  const visible=useMemo(()=>layers.slice(first,first+18),[layers,first]);
  useEffect(()=>{
    const scene=mount(canvas.current!,visible,i=>choose(first+i));
    engine.current=scene;
    return ()=>scene.dispose();
  },[visible,first,choose]);
  useEffect(()=>engine.current?.update(index-first,expanded),[index,first,expanded,visible]);
  const names=new Set(matrices.map(t=>t.name));
  const available=group.tensors.find(t=>names.has(t.name));
  const advance=(by:number)=>choose((index+by+layers.length)%layers.length);
  return <section className="architecture">
    <div className="arch-copy">
      <p className="atlas-caption">{drilling ? parent.name+" / tensors" : "Checkpoint anatomy"}</p>
      <h2>{demo?"GPT-2":source}</h2>
      <p className="arch-total">{human(inventory.payloadBytes)} <span>/</span> {inventory.tensors.length.toLocaleString("en")} tensors</p>
      <nav aria-label="Tensor groups">
        <Button size="sm" variant="outline" aria-label="Previous group" onClick={()=>advance(-1)}>←</Button>
        <span>{index+1} / {layers.length}</span>
        <Button size="sm" variant="outline" aria-label="Next group" onClick={()=>advance(1)}>→</Button>
      </nav>
      <h3>{group.name}</h3>
      <p>{drilling ? group.tensors[0].dtype+" · "+group.tensors[0].shape.join(" × ") : demo && (group.name==="Embeddings" ? "Stores a vector for each vocabulary entry and each position." :
        group.name==="Final normalization" ? "Scales and shifts the final hidden features." :
        "Contains attention, feed-forward and normalization weights.")}</p>
      <div className="arch-share"><i style={{width:(100*group.bytes/(inventory.payloadBytes||1))+"%"}} /></div>
      <p>{human(group.bytes)} · {(100*group.bytes/(inventory.payloadBytes||1)).toFixed(2)}% of payload</p>
      {!drilling && <div className="arch-tensors">
        {group.tensors.map(t=><div key={t.name}><span title={t.name}>{t.name}</span><b>{t.shape.join(" × ") || "Scalar"}</b></div>)}
      </div>}
      <div className="arch-actions">
        <Button variant="outline" onClick={()=>setTensor(drilling ? null : 0)}>{drilling ? "Back to groups" : "Split tensors"}</Button>
      {available ? <Button onClick={()=>inspect(available.name)}>Explore weights　→</Button> :
        <p>Metadata only · open a local checkpoint to read these values.</p>}
      </div>
    </div>
    <div className="arch-scene">
      <canvas ref={canvas} aria-label="Checkpoint assembly. Drag to rotate and click a plate to select a tensor group." />
      <div><span>Drag to rotate　·　Select a plate</span>
      <Button variant="outline" size="sm" onClick={()=>expand(!expanded)}>{expanded?"Compact":"Expand"} stack</Button></div>
    </div>
  </section>;
}
