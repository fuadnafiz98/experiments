import * as T from "three";
import { OrbitControls } from "three/addons/controls/OrbitControls.js";
import type { Tile } from "./weights.ts";

const steps=64;
const tau=Math.PI*2;
const {sin,cos}=Math;

// One indexed polyline and one endpoint per stored column. The three
// coordinate systems share column order and a common sample-wide scale.
function path(mode:number,u:number,t:number,v:number) {
  const a=u*tau;
  const length=Math.sqrt(Math.abs(v));
  if(mode===0) {
    const bend=.16*sin(a*5+2*t)+.06*sin(11*a-4*t)+.032*sin(21*a);
    const r=.51+t*(1.34+.85*length)+bend*(.3+t);
    const angle=a+.94*t+.52*sin(Math.PI*t)*bend+.15*v*t;
    const z=.41*sin(4*a+t*4)+.18*cos(9*a-3*t)+v*t;
    return [cos(angle)*r,sin(angle)*r,z];
  }
  if(mode===1) {
    const x=(t-.5)*7.6;
    const y=.67*sin(x*1.6+u*5)+.22*cos(3*x-u*8)+.33*sin(a*2+x)+v*.94;
    return [x,y+.83-1.66*u,3*(u-.5)];
  }
  const angle=a*3.5+t*4.4;
  const r=.84+.24*sin(a*5+2*t)+t*length*.8;
  return [5.8*(u-.5)+.53*sin(angle),r*sin(angle),r*cos(angle)];
}

export function sculpture(host:HTMLDivElement,tile:Tile,mode:number) {
  const canvas=document.createElement("canvas");
  const context=canvas.getContext("webgl2",{alpha:true,antialias:true});
  if(!context)return;
  const renderer=new T.WebGLRenderer({canvas,context,alpha:true});
  host.append(canvas);
  const scene=new T.Scene();
  const camera=new T.PerspectiveCamera(42,1,.1,100);
  camera.position.set(0,0,8);
  const controls=new OrbitControls(camera,canvas);
  controls.enablePan=false;
  controls.minDistance=3;
  controls.maxDistance=28;
  controls.enableDamping=true;
  const geo=new T.BufferGeometry();
  const dots=new T.BufferGeometry();
  const indices:number[]=[],positions:number[]=[],colors:number[]=[],tips:number[]=[];
  const data=tile.values.map(x=>Number.isFinite(x.value)?x.value:0);
  const peak=Math.max(1e-30,...data.map(Math.abs));
  const palettes=[
    [[1,.28,.08],[.14,.55,1],[.29,1,.94]],
    [[1,.09,.19],[1,.29,.06],[1,.85,.39]],
    [[.2,.36,1],[.68,.22,1],[1,.48,.78]]
  ];
  const uniforms={blend:{value:1},time:{value:0},picked:{value:-1},density:{value:1}};
  const vertexShader=`
    uniform float blend, time, picked, density;
    attribute vec3 tint, oldPosition, oldTint;
    varying vec3 ink;
    void main(){
      vec3 p=mix(oldPosition,position,blend);
      float selected=abs(picked-float(gl_VertexID / ${steps+1}))<.5?1.:0.;
      p.z+=.14*sin(time*1.4+p.x*2.+p.y*2.);
      p.xy*=1.+.023*sin(time+p.z*3.+p.y);
      vec4 mv=modelViewMatrix*vec4(p,1.);
      gl_Position=projectionMatrix*mv;
      gl_PointSize=density*(4.+selected*9.);
      ink=mix(mix(oldTint,tint,blend)*(picked<0.?1.:.34),vec3(1.),selected);
    }`;
  function material(dot:boolean) {
    return new T.ShaderMaterial({uniforms,vertexShader,transparent:true,depthWrite:false,
      blending:T.AdditiveBlending,fragmentShader:`
        varying vec3 ink;
        void main(){
          ${dot?'float f=length(gl_PointCoord-.5); gl_FragColor=vec4(ink*4.+.28,exp(-17.*f*f));':'gl_FragColor=vec4(ink,1.);'}
        }`});
  }
  const lines=new T.LineSegments(geo,material(false));
  const points=new T.Points(dots,material(true));
  scene.add(lines,points);
  for(let i=0;i<tile.columns;i++){
    const offset=i*(steps+1);
    tips.push(offset+steps);
    for(let j=0;j<steps;j++)indices.push(offset+j,offset+j+1);
  }
  geo.setIndex(indices);
  dots.setIndex(tips);
  let start=0,fromRotation=0;
  function update(row:number,next:number) {
    const morph=next!==mode && !matchMedia("(prefers-reduced-motion: reduce)").matches;
    mode=next;
    const palette=palettes[mode];
    fromRotation=lines.rotation.z;
    positions.length=colors.length=0;
    for(let i=0;i<tile.columns;i++) {
      const v=data[row*tile.columns+i]/peak;
      const u=i/tile.columns;
      for(let j=0;j<=steps;j++) {
        const t=j/steps;
        positions.push(...path(mode,u,t,v));
        const light=[3.35,.86,2.4][mode]*(.105+.32*Math.sqrt(Math.abs(v)))*(.74+.26*sin(17*u+6*t))*(v<0?.65:1);
        const heat=mode===0?Math.exp(-t*14):1-t;
        const shine=.5+.5*cos(u*21+t*4);
        for(let k=0;k<3;k++){
          const base=palette[1][k]*(1-shine)+palette[2][k]*shine;
          colors.push(light*(base*(1-heat)+palette[0][k]*heat*1.6));
        }
      }
    }
    for(const [key,old,arr] of [['position','oldPosition',positions],['tint','oldTint',colors]] as const) {
      let attr=geo.getAttribute(key);
      if(!attr) {
        attr=new T.Float32BufferAttribute(arr,3);
        geo.setAttribute(key,attr);dots.setAttribute(key,attr);
        const previous=attr.clone();
        geo.setAttribute(old,previous);dots.setAttribute(old,previous);
      } else {
        const previous=geo.getAttribute(old);
        if(morph) {
          for(let k=0;k<arr.length;k++)previous.array[k]+=(attr.array[k]-previous.array[k])*uniforms.blend.value;
          previous.needsUpdate=true;
        }
        attr.array.set(arr);attr.needsUpdate=true;
      }
    }
    start=performance.now();
    uniforms.blend.value=morph?0:1;
    geo.computeBoundingSphere();
    dots.boundingSphere=geo.boundingSphere;
    request();
  }
  let frame=0,last=0,playing=false;
  function request(){if(!frame)frame=requestAnimationFrame(draw);}
  function draw(now:number){
    frame=0;
    if(playing)uniforms.time.value+=Math.min(50,now-last)*.001;
    last=now;
    const time=uniforms.time.value;
    if(uniforms.blend.value<1)uniforms.blend.value=T.MathUtils.smoothstep(now-start,0,1100);
    const target=mode===0?.34*sin(time*.24):mode===2?.32:-.06;
    lines.rotation.set(.16*sin(time*.45),.23*cos(time*.49),T.MathUtils.lerp(fromRotation,target,uniforms.blend.value));
    points.rotation.copy(lines.rotation);
    controls.update();
    renderer.render(scene,camera);
    if(playing||uniforms.blend.value<1)request();
  }
  controls.addEventListener("change",request);
  const observer=new ResizeObserver(()=>{
    const w=host.clientWidth,h=host.clientHeight;
    if(!w||!h)return;
    const dpr=Math.min(devicePixelRatio,1.75);
    renderer.setPixelRatio(dpr);
    renderer.setSize(w,h);
    uniforms.density.value=dpr;
    camera.aspect=w/h;
    camera.position.setLength(Math.max(8.35,9.3/camera.aspect));
    camera.updateProjectionMatrix();request();
  });
  observer.observe(host);
  return {
    update,
    highlight(i:number){uniforms.picked.value=i;request();},
    play(active:boolean){playing=active;request();},
    dispose(){
      observer.disconnect();cancelAnimationFrame(frame);controls.dispose();
      geo.dispose();dots.dispose();lines.material.dispose();points.material.dispose();
      renderer.dispose();canvas.remove();
    }
  };
}
