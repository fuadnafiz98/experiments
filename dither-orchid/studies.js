import { orchid } from './flower.js'

const {sin,cos,PI}=Math
const tau=2*PI
function oval(c,x,y,w,h,fill,angle=0){
  c.beginPath()
  c.ellipse(x,y,w,h,angle,0,tau)
  c.fillStyle=fill
  c.fill()
}
function wash(c,x,y,r,colors){
  const g=c.createRadialGradient(x,y,0,x,y,r)
  colors.forEach((v,i)=>g.addColorStop(i/(colors.length-1),v))
  return g
}
function line(c,path,color,width){
  c.strokeStyle=color
  c.lineWidth=width
  c.stroke(path)
}

// Wing markings follow the same hinge as the membrane.
function butterfly(c,t){
  const beat=6*t+.6*sin(2*t)
  c.translate(400+80*sin(t),230+23*cos(2*t)+7*sin(beat))
  c.rotate(.23*cos(t)-.15)
  for(const side of [-1,1]){
    c.save()
    c.scale(side,1)
    c.save()
    const angle=.76-.73*cos(beat)
    c.transform(cos(angle)*.86+.14,.12*sin(angle),0,1,0,0)
    const edge='#173e82'
    const wing=new Path2D('M0 5 Q35 -78 148 -140 C210 -178 238 -177 217 -129 Q203 -116 204 -92 Q187 -76 190 -57 Q170 -48 169 -27 Q151 -4 117 5 Q170 23 140 57 Q141 79 118 83 Q116 104 97 104 Q89 117 75 110 Q53 142 47 157 Q49 121 54 105 Q19 110 0 5')
    c.fillStyle=wash(c,70,0,190,[edge,'#409dea','#98ffff','#3675c4',edge])
    c.fill(wing)
    c.save()
    c.clip(wing)
    line(c,wing,edge,29)
    for(let i=0;i<100;i++){
      const a=i*.033-1.6
      line(c,new Path2D('M0 0 L'+270*cos(a)+' '+270*sin(a)),'#ffffff44',.8)
    }
    for(const [x,y] of [[225,-164],[206,-100],[190,-60],[174,-27],[135,0],[155,39],[130,77],[96,110],[61,116]]){
      line(c,new Path2D(`M0 4 Q${x*.57} ${y*.2-13} ${x} ${y}`),edge,2.4)
      for(let j=0;j<3;j++)oval(c,x*.84-j*4,y*.84+j*4,4-j,6-j,'#ebffff',.5)
    }
    for(let i=0;i<9;i++)oval(c,86+i*14,-89-i*8,3+i*.42,9,'#d7ffff',.8)
    oval(c,94,69,14,16,edge)
    oval(c,96,67,9,10,'#91ffff')
    oval(c,97,65,6,7,edge)
    c.restore()
    c.restore()
    line(c,new Path2D('M0 -34 Q8 -83 42 -94'),edge,2)
    oval(c,42,-94,4,2,edge,-.5)
    c.restore()
  }
  oval(c,0,10,8,66,'#102e65')
  oval(c,0,-12,12,30,'#153f76')
  oval(c,0,-45,9,9,'#122c56')
  oval(c,-3,-12,3,21,'#73bcf3')
}

function jellyfish(c,t){
  for(let i=0;i<65;i++){
    const y=450-((i*73+450*t/tau)%450)
    oval(c,(i*319)%800+8*sin(i+t),y,1+i%3,1+i%3,'#ffd7ce')
  }
  const pulse=sin(t*3)
  c.translate(400+54*cos(t),161+23*sin(t)+12*cos(3*t))
  c.rotate(.23*sin(t)-.22)
  const w=132+18*pulse
  for(let i=-16;i<=16;i++){
    const ribbon=i%4===0
    const path=new Path2D()
    for(let j=0;j<=110;j++){
      const u=j/110
      const x=w*i/18*(1-.45*u)+u*(43*sin(8*u-2*t+i*.45)+24*sin(13*u-t))+9*u*sin(39*u+i-3*t)
      const y=12+u*(220+42*cos(i*17)+12*sin(i+t))
      path.lineTo(x,y)
      if(ribbon)oval(c,x,y,3+6*(1-u)*(1+sin(j*.8-4*t)),3,'#fa745b60',sin(j*.5-t))
    }
    line(c,path,i%2?'#ee5646aa':'#ff9677aa',ribbon?3:1.5)
  }
  c.scale(w/132,1-.10*pulse)
  oval(c,0,12,130,36,wash(c,0,4,130,['#992567','#ff5939','#ffb772']))
  const bell=new Path2D('M-132 15 C-132 -157 132 -157 132 15 Q0 -31 -132 15')
  c.fillStyle=wash(c,-38,-74,173,['#fff7dd','#ffb682','#ff534b','#c43155'])
  c.fill(bell)
  c.save()
  c.clip(bell)
  for(let i=-14;i<=14;i++){
    line(c,new Path2D(`M-12 -130 Q${i*10} -96 ${i*9.5} 24`),'#fff7cf66',i%3?1:4)
    for(let j=0;j<8;j++)oval(c,i*10+4*cos(j),-10-j*13+9*sin(i*j),1+j%3,2,'#fffada88')
  }
  c.restore()
  for(let i=-14;i<=14;i++)oval(c,i*9,8+i*i*.066,7,8+3*cos(i+3*t),'#ff9879')
}

export const scenes=['Orchid','Butterfly','Jellyfish']
export function renderer(canvas){
  const buffer=document.createElement('canvas')
  const {width,height}=canvas
  buffer.width=width
  buffer.height=height
  const bloom=orchid(buffer)
  const c=canvas.getContext('2d',{willReadFrequently:true})
  const matrix=[11,4,8,7,1,14,2,13,9,6,10,5,3,12,0,15]
  return (scene,phase,strength)=>{
    c.fillStyle='white'
    c.fillRect(0,0,width,height)
    if(scene===0){
      bloom(.24+phase*5.2)
      c.drawImage(buffer,0,0)
    }else{
      c.save()
      ;(scene===1?butterfly:jellyfish)(c,phase*tau)
      c.restore()
    }
    if(!strength)return
    const pixels=c.getImageData(0,0,width,height)
    const data=pixels.data
    for(let y=0,k=0;y<height;y++)for(let x=0;x<width;x++,k+=4){
      const density=255-Math.min(data[k],data[k+1],data[k+2])
      if(!density)continue
      const limit=scene===0?118:245
      const threshold=(matrix[(y%4)*4+x%4]+.5)/16
      const factor=1+strength*((density>threshold*limit?limit/density:0)-1)
      for(let i=k;i<k+3;i++)data[i]=255-(255-data[i])*factor
    }
    c.putImageData(pixels,0,0)
  }
}
