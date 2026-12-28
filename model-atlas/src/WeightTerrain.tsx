import { useEffect, useRef } from "react";
import { OrthographicCamera, Vector3 } from "three";
import type { Tile } from "./weights.ts";

type Props = {
  tile: Tile;
  row: number;
  column: number;
  spread: boolean;
  onPick: (row: number, col: number, open: boolean) => void;
};

type Point = { x: number; y: number; z: number; value: number; index: number };

function surface(tile: Tile) {
  const peak = Math.max(1e-30, ...tile.values.map(({value}) => Number.isFinite(value) ? Math.abs(value) : 0));
  const folds = Math.ceil(tile.columns / 128);
  const across = Math.ceil(tile.columns / folds);
  const lines = tile.rows * folds;
  const vertices = tile.values.map(({value}, index) => {
    const column = index % tile.columns;
    const row = Math.floor(index / tile.columns);
    const line = row * folds + Math.floor(column / across);
    const strength = Number.isFinite(value) ? Math.sqrt(Math.abs(value) / peak) : 1;
    return {
      x: across === 1 ? 0 : ((column % across) / (across - 1) - .5) * 10,
      y: strength * 2.8,
      z: lines === 1 ? 0 : (line / (lines - 1) - .5) * 6.8,
      line, row, value, index,
    };
  });
  return { vertices, folds };
}

const cyan = "#51e9ff";
const gold = "#ffad53";
const color = (v: number) => !Number.isFinite(v) ? "#fff" : v < 0 ? gold : cyan;

export function WeightTerrain(props: Props) {
  const stage = useRef<HTMLCanvasElement>(null);
  const state = useRef(props);
  const refresh = useRef<() => void>(() => {});
  useEffect(() => { state.current = props; refresh.current(); }, [props]);
  const { tile } = props;

  useEffect(() => {
    const canvas = stage.current!;
    const ctx = canvas.getContext("2d")!;
    const { vertices, folds } = surface(tile);
    const camera = new OrthographicCamera(-1,1,1,-1,.1,100);
    const vector = new Vector3();
    const points: Point[] = vertices.map(({index,value}) => ({x:0,y:0,z:0,index,value}));
    const strips: Point[][] = Array.from({length:tile.rows*folds},()=>[]);
    for (const v of vertices) strips[v.line].push(points[v.index]);
    let yaw = .59;
    let pitch = .52;
    let zoom = 1;
    let separation = 0;
    let frame = 0;
    const reduce = matchMedia("(prefers-reduced-motion: reduce)").matches;
    const intro = performance.now();
    let drag: {x: number; y: number; yaw: number; pitch: number; moved: boolean} | undefined;

    function render(now: number) {
      frame = 0;
      const {row, column, spread} = state.current;
      const target = spread ? 1 : 0;
      separation += (target - separation) * (reduce ? 1 : .16);
      if (Math.abs(target - separation) < .002) separation = target;
      const enter = reduce ? 1 : 1 - Math.pow(1-Math.min(1,Math.max(0,(now-intro)/1000)),3);
      const angle = yaw + (1-enter)*.35;
      const {width:w, height:h} = canvas.getBoundingClientRect();
      if (!w || !h) return;
      const ratio = Math.min(devicePixelRatio,2);
      const bw = Math.round(w*ratio), bh = Math.round(h*ratio);
      if (canvas.width !== bw || canvas.height !== bh) { canvas.width=bw; canvas.height=bh; }
      ctx.setTransform(ratio,0,0,ratio,0,0);
      ctx.clearRect(0,0,w,h);
      const scale = Math.min(w/14.3,h/(8.9+separation*2.7)) * zoom;
      camera.position.set(Math.sin(angle)*Math.cos(pitch)*20,Math.sin(pitch)*20,Math.cos(angle)*Math.cos(pitch)*20);
      camera.lookAt(0,0,0);
      camera.updateMatrixWorld();
      function project(x: number,y: number,z: number) {
        vector.set(x,y,z).applyMatrix4(camera.matrixWorldInverse);
        return {x:w/2+vector.x*scale, y:h*.5-(vector.y-.58)*scale, z:vector.z};
      }
      function line(a: {x:number;y:number}, b: {x:number;y:number}, ink: string, thickness=1) {
        ctx.strokeStyle=ink;
        ctx.lineWidth=thickness;
        ctx.beginPath(); ctx.moveTo(a.x,a.y); ctx.lineTo(b.x,b.y); ctx.stroke();
      }
      const depth = 3.4 + separation*2;
      for(let d=-12;d<=12;d++) {
        line(project(d*.5,-.35,-depth-.5),project(d*.5,-.35,depth+.5),"#468dab36",.75);
        line(project(-6,-.35,d*(depth+.5)/12),project(6,-.35,d*(depth+.5)/12),"#468dab36",.75);
      }
      for(const x of [-5,5]) for(const z of [-depth,depth]) {
        const base=project(x,-.35,z);
        line(base,project(x,2.65,z),"#78e6ff45");
        line(base,project(x*.86,-.35,z),"#75dcf0");
        line(base,project(x,-.35,z*.8),"#75dcf0");
      }
      const selectedRow = row-tile.row;
      const active = selectedRow*tile.columns+column-tile.column;
      // Each row folds into strips. Preserve its column order as strips separate.
      for(const v of vertices) {
        const z = v.z + separation*4*(v.row/Math.max(1,tile.rows-1)-.5);
        const lift = v.row === selectedRow ? separation*1.1 : 0;
        const pos = project(v.x,v.y*enter+lift,z);
        Object.assign(points[v.index],pos);
      }
      const order = Array.from({length:tile.rows*folds},(_,i)=>i);
      if (Math.cos(angle)<0) order.reverse();

      // Paint the far ridges first so the translucent faces occlude their neighbors.
      for (const index of order) {
        const strip = strips[index];
        const focused = Math.floor(index/folds)===selectedRow;
        if(!strip.length) continue;
        ctx.beginPath();
        for(const pt of strip) ctx.lineTo(pt.x,pt.y);
        for(let i=strip.length-1;i>=0;i--) {
          const pt=strip[i];
          ctx.lineTo(pt.x,pt.y+vertices[pt.index].y*scale*Math.cos(pitch)*enter);
        }
        ctx.closePath();
        ctx.fillStyle=focused ? "#17618170" : "#03122485";
        ctx.fill();
        ctx.beginPath();
        for (const pt of strip) ctx.lineTo(pt.x,pt.y);
        ctx.strokeStyle = focused ? "#8deafbc0" : "#579bc575";
        ctx.lineWidth = focused ? 1 : .65;
        ctx.stroke();
        for (const negative of [false,true]) {
          ctx.beginPath();
          for (const pt of strip) {
            if ((pt.value<0)!==negative) continue;
            const height=vertices[pt.index].y*scale*Math.cos(pitch)*enter;
            ctx.moveTo(pt.x,pt.y);
            ctx.lineTo(pt.x,pt.y+height);
          }
          ctx.strokeStyle=(negative ? gold : cyan)+(focused ? "60" : "29");
          ctx.lineWidth=.85;
          ctx.stroke();
        }
        for(let i=0;i<strip.length;i++) {
          const p=strip[i];
          const ink=color(p.value);
          const size=(focused ? 2.7 : 1.45) + vertices[p.index].y*.5;
          ctx.fillStyle=ink;
          ctx.fillRect(p.x-size/2,p.y-size/2,size,size);
          if(focused || vertices[p.index].y>1.3) {
            ctx.fillStyle=ink+"20";
            ctx.fillRect(p.x-size,p.y-size,size*2,size*2);
          }
        }

      }
      const p=points[active];
      if(p) {
        const side = p.x>w/2 ? -1 : 1;
        const y = Math.max(45,Math.min(h-6,p.y-78));
        const elbow = {x:p.x+side*46,y};
        const end = {x:elbow.x+side*134,y};
        line(p,elbow,"#c6faff");
        line(elbow,end,"#c6faff");
        ctx.beginPath(); ctx.arc(p.x,p.y,7,0,2*Math.PI);
        ctx.strokeStyle="#fff"; ctx.lineWidth=1.5; ctx.stroke();
        ctx.fillStyle="#fff"; ctx.fillRect(p.x-2,p.y-2,4,4);
        const left=Math.max(0,Math.min(w-134,elbow.x,end.x));
        ctx.fillStyle="#04131eef"; ctx.fillRect(left,y-41,134,40);
        ctx.font='11px "Maple Mono",monospace';
        ctx.fillStyle="#ceecf6"; ctx.fillText(`R${row}  /  C${column}`,left+8,y-26);
        ctx.fillStyle=color(p.value); ctx.font='14px "Maple Mono",monospace';
        ctx.fillText(p.value.toPrecision(6),left+8,y-8);
      }
      if(enter<1 || separation!==target) schedule();
    }
    function schedule() {
      if(!frame) frame=requestAnimationFrame(render);
    }
    function locate(event: PointerEvent, open: boolean) {
      let best = 140;
      let hit: Point | undefined;
      for(const p of points) {
        const d=(p.x-event.offsetX)**2+(p.y-event.offsetY)**2;
        if(d<best) { best=d; hit=p; }
      }
      if(hit) state.current.onPick(tile.row+Math.floor(hit.index/tile.columns),tile.column+hit.index%tile.columns,open);
    }
    function down(e: PointerEvent) {
      canvas.setPointerCapture(e.pointerId);
      drag={x:e.clientX,y:e.clientY,yaw,pitch,moved:false};
    }
    function move(e: PointerEvent) {
      if(!drag) { if (!state.current.spread) locate(e,false); return; }
      const dx=e.clientX-drag.x, dy=e.clientY-drag.y;
      if(Math.hypot(dx,dy)>4) drag.moved=true;
      if(!drag.moved) return;
      yaw=drag.yaw+dx*.008;
      pitch=Math.max(.12,Math.min(1.48,drag.pitch+dy*.006));
      schedule();
    }
    function up(e: PointerEvent) {
      if(drag && !drag.moved) locate(e,true);
      drag=undefined;
    }
    function cancel() { drag=undefined; }
    function wheel(e: WheelEvent) {
      e.preventDefault();
      zoom=Math.min(2.2,Math.max(.65,zoom*Math.exp(-e.deltaY*.001)));
      schedule();
    }
    refresh.current=schedule;
    const observer=new ResizeObserver(schedule);
    observer.observe(canvas);
    canvas.addEventListener("pointerdown",down);
    canvas.addEventListener("pointermove",move);
    canvas.addEventListener("pointerup",up);
    canvas.addEventListener("pointercancel",cancel);
    canvas.addEventListener("wheel",wheel,{passive:false});
    schedule();
    return () => {
      observer.disconnect();
      cancelAnimationFrame(frame);
      canvas.removeEventListener("pointerdown",down);
      canvas.removeEventListener("pointermove",move);
      canvas.removeEventListener("pointerup",up);
      canvas.removeEventListener("pointercancel",cancel);
      canvas.removeEventListener("wheel",wheel);
    };
  },[tile]);
  return <canvas ref={stage} className="atlas-schematic atlas-terrain" tabIndex={0}
    aria-label="Weight landscape. Drag to rotate, scroll to zoom, click a point to inspect it."
    onKeyDown={e => {
      if(e.key==="Enter") props.onPick(props.row,props.column,true);
      else if(e.key==="ArrowLeft") props.onPick(props.row,props.column-1,false);
      else if(e.key==="ArrowRight") props.onPick(props.row,props.column+1,false);
      else if(e.key==="ArrowUp") props.onPick(props.row-1,props.column,false);
      else if(e.key==="ArrowDown") props.onPick(props.row+1,props.column,false);
      else return;
      e.preventDefault();
    }} />;
}
