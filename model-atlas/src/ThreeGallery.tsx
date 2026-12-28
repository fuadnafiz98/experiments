import Studio from "./Studio.tsx";
// Adapted from mrdoob/three.js r187 examples. See public/three-license.txt.
import { useEffect, useMemo, useRef, useState } from "react";
import * as THREE from "three";
import { CSS3DObject, CSS3DRenderer } from "three/addons/renderers/CSS3DRenderer.js";
import { OrbitControls } from "three/addons/controls/OrbitControls.js";
import { Button } from "@workspace/ui/components/button";
import { human } from "./ModelInternals.tsx";
import type { Tensor, Inventory } from "./safetensors.ts";
import { readTile, type Tile } from "./weights.ts";
import "./gallery.css";

const modes = ["Sphere", "Helix", "Table", "Grid", "Waves"] as const;
type Mode = typeof modes[number];
type Props = {
  art:boolean; matrixChoice:React.ReactNode; current:Tensor;
  inventory: Inventory;
  matrices: Tensor[];
  demos: Map<string,string>;
  reader: Worker | null;
  source: string;
  open: () => void;
  inspect: (name:string) => void;
  notice: string;
};

function identity(t:Tensor) {
  const name=t.name;
  if (/attn.bias$/.test(name)) return ["Mask","Attention mask","#ffd483"];
  if (/attn|attention|[qkv]_proj/.test(name)) return ["Att","Attention","#51f2e7"];
  if (/mlp|feed_forward|ffn/.test(name)) return ["MLP","Feed-forward","#b993ff"];
  if (/embed|wte|wpe/.test(name)) return ["Emb","Embedding","#ffae62"];
  if (/norm|ln_/.test(name)) return ["LN","Normalization","#ff739e"];
  return [t.dtype,"Tensor","#9bbcff"];
}

// css3d_periodictable: the same CSS3DObjects travel between four target poses.
function deck(host:HTMLDivElement,tensors:Tensor[],select:(tensor:Tensor)=>void) {
  const renderer=new CSS3DRenderer();
  host.append(renderer.domElement);
  const scene=new THREE.Scene();
  const camera=new THREE.PerspectiveCamera(42,1,1,20000);
  camera.position.z=2600;
  const controls=new OrbitControls(camera,renderer.domElement);
  controls.enablePan=false;
  controls.minDistance=460;
  controls.maxDistance=14000;
  controls.enableDamping=false;
  const reduce=matchMedia("(prefers-reduced-motion: reduce)").matches;
  const count=tensors.length;
  const radius=Math.max(210,Math.sqrt(count)*56);
  const cols=Math.ceil(Math.sqrt(count*1.65));
  const rows=Math.ceil(count/cols);
  const side=Math.ceil(Math.cbrt(count));
  const vector=new THREE.Vector3();
  // OrbitControls captures the pointer on its root during a drag.
  let press:{x:number;y:number;tensor:Tensor}|undefined;
  function release(e:PointerEvent) {
    if(press && Math.hypot(e.clientX-press.x,e.clientY-press.y)<6) select(press.tensor);
    press=undefined;
  }
  host.addEventListener("pointerup",release);
  host.onpointercancel=()=>{press=undefined;};
  const objects=tensors.map((tensor,i)=>{
    const el=document.createElement("button");
    const [symbol,role,color]=identity(tensor);
    el.className="tensor-atom";
    el.style.setProperty("--ink",color);
    el.setAttribute("aria-label",tensor.name);
    const block=tensor.name.match(/(?:^|\.)(?:h|blocks?|layers?)\.(\d+)\./);
    for(const text of [block?"Block "+block[1]:role,symbol,tensor.name.split(".").slice(-2).join("."),human(tensor.end-tensor.start)]) {
      const part=document.createElement("span");
      part.textContent=text;
      el.append(part);
    }
    el.onpointerdown=e=>{press={x:e.clientX,y:e.clientY,tensor};};
    el.onclick=e=>{if(!e.detail) select(tensor);};
    const obj=new CSS3DObject(el);
    const sphere=new THREE.Object3D();
    const phi=Math.acos(-1+2*(i+.5)/count);
    const theta=count===1 ? 0 : Math.sqrt(count*Math.PI)*phi;
    sphere.position.setFromSphericalCoords(radius,phi,theta);
    sphere.lookAt(vector.copy(sphere.position).multiplyScalar(2));
    const helix=new THREE.Object3D();
    const angle=count===1 ? 0 : i*.175+Math.PI;
    helix.position.setFromCylindricalCoords(790,angle,((count-1)/2-i)*13);
    helix.lookAt(vector.set(helix.position.x*2,helix.position.y,helix.position.z*2));
    const table=new THREE.Object3D();
    table.position.set((i%cols-(cols-1)/2)*136,((rows-1)/2-Math.floor(i/cols))*157,0);
    const grid=new THREE.Object3D();
    grid.position.set((i%side-(side-1)/2)*225,((side-1)/2-Math.floor(i/side)%side)*225,(Math.floor(i/(side*side))-(side-1)/2)*240);
    obj.position.copy(sphere.position).multiplyScalar(1.7);
    obj.quaternion.copy(sphere.quaternion);
    scene.add(obj);
    return {obj,poses:{Sphere:sphere,Helix:helix,Table:table,Grid:grid},from:obj.position.clone(),q:obj.quaternion.clone()};
  });
  let mode:Exclude<Mode,"Waves">="Sphere";
  let start=0,frame=0,spin=!reduce,animating=false;
  function fit() {
    const w=host.clientWidth,h=host.clientHeight;
    if(!w||!h) return;
    camera.aspect=w/h;
    camera.updateProjectionMatrix();
    renderer.setSize(w,h);
    const distance={
      Sphere:(radius+98)*3.32/Math.min(1,camera.aspect),
      Helix:Math.max(930/camera.aspect, count*6.5+100)*3.35+800,
      Table:Math.max(cols*68/camera.aspect,rows*79)*3.8,
      Grid:side*129*3.1/Math.min(1,camera.aspect)+side*115,
    }[mode];
    controls.maxDistance=Math.max(14000,distance*2);
    camera.far=controls.maxDistance+5000;
    camera.updateProjectionMatrix();
    camera.position.set(0,0,distance);
    if(mode==="Grid") camera.position.set(.4,.25,1).setLength(distance);
    controls.update();
    request();
  }
  function draw(now:number) {
    frame=0;
    const time=reduce?2:(now-start)/1050;
    if(animating) {
      animating=time<1.31;
      objects.forEach(({obj,poses,from,q},i)=>{
        const t=Math.max(0,Math.min(1,time-(i%17)*.018));
        const f=t*t*(3-2*t);
        obj.position.lerpVectors(from,poses[mode].position,f);
        obj.quaternion.slerpQuaternions(q,poses[mode].quaternion,f);
      });
    }
    controls.autoRotate=spin && mode!=="Table";
    controls.autoRotateSpeed=.9;
    controls.update();
    renderer.render(scene,camera);
    if(time<1.4||controls.autoRotate) request();
  }
  function request() {if(!frame) frame=requestAnimationFrame(draw);}
  controls.addEventListener("change",request);
  const observer=new ResizeObserver(fit);
  observer.observe(host);
  return {
    change(next:Exclude<Mode,"Waves">) {
      mode=next;
      animating=!reduce;
      start=performance.now();
      objects.forEach(({obj,poses,from,q})=>{
        from.copy(obj.position);q.copy(obj.quaternion);
        if(reduce) {obj.position.copy(poses[mode].position);obj.quaternion.copy(poses[mode].quaternion);}
      });
      fit();
    },
    spin(value:boolean){spin=value;request();},
    dispose(){host.removeEventListener("pointerup",release);host.onpointercancel=null;observer.disconnect();cancelAnimationFrame(frame);controls.dispose();renderer.domElement.remove();}
  };
}

// webgl_points_waves + webgl_buffergeometry_custom_attributes_particles.
// The sine envelope animates the display. Each point's sign and base size come from the file.
function waves(host:HTMLDivElement,tile:Tile) {
  const canvas=document.createElement("canvas");
  const gl=canvas.getContext("webgl2",{alpha:true,antialias:true});
  if(!gl) return null;
  const renderer=new THREE.WebGLRenderer({canvas,context:gl,alpha:true});
  host.append(canvas);
  const scene=new THREE.Scene();
  const camera=new THREE.PerspectiveCamera(48,1,.1,5000);
  const controls=new OrbitControls(camera,canvas);
  controls.enablePan=false;
  controls.minDistance=80;
  controls.maxDistance=2000;
  const geometry=new THREE.BufferGeometry();
  const positions=[],colors=[],sizes=[];
  const peak=Math.max(1e-30,...tile.values.map(t=>Number.isFinite(t.value)?Math.abs(t.value):0));
  const folds=Math.ceil(tile.columns/128);
  const width=Math.ceil(tile.columns/folds);
  const height=folds*tile.rows;
  for(let i=0;i<tile.values.length;i++) {
    const x=(i%tile.columns)%width;
    const y=Math.floor(i/tile.columns)*folds+Math.floor((i%tile.columns)/width);
    const v=tile.values[i].value;
    const amplitude=Number.isFinite(v)?Math.sqrt(Math.abs(v)/peak):0;
    positions.push((x-(width-1)/2)*5,(v<0?-1:1)*amplitude*11,(y-(height-1)/2)*5);
    colors.push(...(!Number.isFinite(v) || v===0 ? [.6,.6,.6] : v<0?[1,.22,.45]:[.1,.86,1]));
    sizes.push(2+amplitude*9);
  }
  geometry.setAttribute("position",new THREE.Float32BufferAttribute(positions,3));
  geometry.setAttribute("color",new THREE.Float32BufferAttribute(colors,3));
  geometry.setAttribute("size",new THREE.Float32BufferAttribute(sizes,1));
  const uniforms={time:{value:0},pixelScale:{value:1}};
  const material=new THREE.ShaderMaterial({
    uniforms,vertexColors:true,transparent:true,depthWrite:false,blending:THREE.AdditiveBlending,
    vertexShader:`
      attribute float size;
      uniform float time;
      uniform float pixelScale;
      varying vec3 vColor;
      void main(){
        vec3 p=position;
        float wave=sin(p.x*.035+time)+sin(p.z*.045+time*.84);
        p.y+=wave*26.;
        vec4 mvPosition=modelViewMatrix*vec4(p,1.);
        gl_Position=projectionMatrix*mvPosition;
        gl_PointSize=clamp(size*pixelScale/max(1.,-mvPosition.z),2.,70.);
        vColor=color*(.75+.18*wave);
      }`,
    fragmentShader:`
      varying vec3 vColor;
      void main(){
        float d=length(gl_PointCoord-.5)*2.;
        if(d>1.) discard;
        gl_FragColor=vec4(vColor,exp(-d*d*6.)+.18*exp(-d*d*2.));
      }`
  });
  const points=new THREE.Points(geometry,material);
  points.frustumCulled=false;
  scene.add(points);
  let frame=0,last=0,playing=false;
  function draw(now:number) {
    frame=0;
    if(playing) uniforms.time.value+=Math.min(60,now-last)*.0012;
    last=now;
    renderer.render(scene,camera);
    if(playing) request();
  }
  function request(){if(!frame)frame=requestAnimationFrame(draw);}
  controls.addEventListener("change",request);
  const observer=new ResizeObserver(()=>{
    const w=host.clientWidth,h=host.clientHeight;
    if(!w||!h)return;
    const ratio=Math.min(2,devicePixelRatio);
    renderer.setPixelRatio(ratio);
    renderer.setSize(w,h);
    camera.aspect=w/h;
    camera.position.set(120,174,390).setLength(Math.max(215,width*3.6/camera.aspect+height*2));
    camera.updateProjectionMatrix();
    uniforms.pixelScale.value=h*ratio*1.35;
    controls.update();request();
  });
  observer.observe(host);
  return {
    spin(value:boolean){playing=value;request();},
    dispose(){cancelAnimationFrame(frame);observer.disconnect();controls.dispose();geometry.dispose();material.dispose();renderer.dispose();canvas.remove();}
  };
}

let serial=0;
export default function ThreeGallery({art,current,matrixChoice,inventory,matrices,demos,reader,source,open,inspect,notice}:Props) {
  const [mode,setMode]=useState<Mode>("Sphere");
  const [page,setPage]=useState(0);
  const [selected,select]=useState<Tensor>();
  const [running,play]=useState(()=>!matchMedia("(prefers-reduced-motion: reduce)").matches);
  const [tile,setTile]=useState<Tile>();
  const [error,fail]=useState("");
  const host=useRef<HTMLDivElement>(null);
  const engine=useRef<ReturnType<typeof deck>|NonNullable<ReturnType<typeof waves>>|null>(null);
  const tensors=useMemo(()=>inventory.tensors.slice(page*180,page*180+180),[inventory,page]);
  const matrix=art?current:selected && matrices.includes(selected)?selected:matrices[0];
  const water=mode==="Waves";
  useEffect(()=>{
    fail("");
    if(!water && !art) return;
    setTile(undefined);
    const id="waves-"+ ++serial;
    let live=true;
    function receive({data}:MessageEvent) {
      if(data.id!==id)return;
      if(data.error) fail(data.error);
      else setTile(data.tile);
    }
    if(reader) {
      reader.addEventListener("message",receive);
      reader.postMessage({id,name:matrix.name,row:0,column:0,landscape:true});
    } else {
      const file=new Blob([Uint8Array.from(atob(demos.get(matrix.name)!.split(",")[1]),c=>c.charCodeAt(0))]);
      const sample={...matrix,shape:[12,matrix.shape[1]],start:0,end:file.size};
      readTile(file,{headerBytes:0,payloadBytes:file.size,tensors:[sample]},matrix.name,0,0,false,true)
        .then(result=>{if(live)setTile(result);}).catch(e=>{if(live)fail(String(e));});
    }
    return ()=>{live=false;reader?.removeEventListener("message",receive);};
  },[water,art,reader,matrix,demos]);
  useEffect(()=>{
    if(art)return;
    const el=host.current!;
    const scene=water ? tile && waves(el,tile) : deck(el,tensors,select);
    if(scene===null) fail("Waves needs WebGL 2. Choose a tensor layout below.");
    engine.current=scene??null;
    return ()=>{scene?.dispose();engine.current=null;};
  },[water,tile,tensors]);
  useEffect(()=>{
    const scene=engine.current;
    if(scene && "change" in scene && mode!=="Waves") scene.change(mode);
  },[mode,tensors,tile]);
  useEffect(()=>{engine.current?.spin(running && (!selected || water));},[running,selected,water,tile,tensors]);
  if(art)return <Studio key={matrix.name} tile={tile} picker={matrixChoice} model={reader?source:"GPT-2"} notice={notice||error} open={open} inspect={()=>inspect(matrix.name)}/>;
  return <section className="three-gallery" data-layout={mode}>
    <div className="gallery-stage" ref={host}/>
    <div className="gallery-title">
      <span>{reader?source:"GPT-2"}　/　{water?"WEIGHTS":"TENSORS"}</span>
      <h1>{water?"Weight waves":"Model Atlas"}</h1>
      <p>{water ? `${matrix.name} · ${tile?.values.length.toLocaleString("en")??"…"} values` :
       `${inventory.tensors.length.toLocaleString("en")} named arrays · ${human(inventory.payloadBytes)}`}</p>
    </div>
    <div className="gallery-actions">
      <Button variant="ghost" onClick={()=>{location.hash="studio";}}>Studio</Button>
      <Button variant="ghost" onClick={()=>{location.hash="guide";}}>Guide</Button>
      <Button variant="outline" onClick={open}>Open SafeTensors</Button>
    </div>
    {(notice||error) && <p role="status" className="gallery-message">{notice||error}</p>}
    {selected && !water && <div className="gallery-detail">
      <Button size="sm" variant="ghost" onClick={()=>select(undefined)}>Close</Button>
      <h2>{identity(selected)[1]}</h2>
      <p>{selected.name}</p>
      <p>{selected.shape.join(" × ")||"Scalar"} · {selected.dtype} · {human(selected.end-selected.start)}</p>
      {matrices.includes(selected) ? <Button onClick={()=>inspect(selected.name)}>Inspect weights</Button> : <small>Metadata only</small>}
    </div>}
    <footer>
      {inventory.tensors.length>180 && !water && <Button size="sm" variant="outline" onClick={()=>{select(undefined);setPage((page+1)%Math.ceil(inventory.tensors.length/180));}}>Next batch · {page+1}/{Math.ceil(inventory.tensors.length/180)}</Button>}
      <p>{water?"Cyan +  /  Pink −  ·  Larger dots mean stronger weights. Wave motion is illustrative.":"Drag to orbit · Scroll to zoom · Choose a tensor to see its shape and size"}</p>
      <nav>{modes.map(m=><Button key={m} size="sm" variant={mode===m?"default":"ghost"} aria-pressed={mode===m}
        onClick={()=>{if(m!==mode){if(m==="Waves")setTile(undefined);else select(undefined);setMode(m);}}}>{m}</Button>)}
        {mode!=="Table" && (!selected || water) && <Button size="sm" variant="outline" onClick={()=>play(!running)}>{running?"Pause":"Play"}</Button>}
      </nav>
    </footer>
  </section>;
}
