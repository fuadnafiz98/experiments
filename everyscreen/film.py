from PIL import Image,ImageDraw,ImageFont
import json,subprocess,statistics,functools
modes=['independent','sync','visible']
names=['100 independent apps','100 synced views','Visible only']
colors=['#ffac80','#71f1c8','#baa6ff']
logs=[json.load(open('capture/'+m+'/log.json')) for m in modes]
bg='#0c1019'
muted='#a3afc5'
white='#f6f7ff'
@functools.lru_cache(None)
def font(n,b):
 return ImageFont.truetype('/usr/share/fonts/truetype/dejavu/DejaVuSans'+('-Bold' if b else '')+'.ttf',n)
def text(x,y,s,n=24,c=white,b=False):
 d.text((x,y),s,font=font(n,b),fill=c)
def frame():
 global im,d
 im=Image.new('RGB',(1600,1000),bg)
 d=ImageDraw.Draw(im)
 text(44,30,'every',32,white,True)
 text(145,30,'screen',32,colors[1],True)
 text(1120,39,'NEXT.JS DEV    /    CHROMIUM    /    2 vCPU',19,muted,True)
 d.line((44,93,1556,93),'#2d3747',2)
def stats(a,b):
 dt=(b['time']-a['time'])/1000
 return [dt,*[(b[k]-a[k]) for k in ('browser','next','gpu')]]
def summary(l):
 t,b,s,g=stats(l['start'],l['ready'])
 u,c,r,h=stats(l['before'],l['after'])
 return [f'{t:.2f} s',f'{b+s:.2f} s',f'{c+r:.2f} s',f'{l["before"]["ram"]:.0f} MiB',f'{l["before"]["serverRam"]:.0f} MiB',f'{g+h:.2f} s',str(l['mounted'])]
for l in logs:print(summary(l),flush=True)
ff=subprocess.Popen(['ffmpeg','-loglevel','error','-y','-f','rawvideo','-pix_fmt','rgb24','-s','1600x1000','-r','10','-i','-','-c:v','libx264','-preset','veryfast','-threads','2','-crf','17','-pix_fmt','yuv420p','-movflags','+faststart','../everyscreen.mp4'],stdin=subprocess.PIPE)
def hold(t):
 raw=im.tobytes()
 for _ in range(round(t*10)):ff.stdin.write(raw)
frame()
text(48,170,'100 views under load',78,white,True)
text(52,290,'Six synchronized changes across a Next.js development dashboard',36,colors[1])
for i,(k,v) in enumerate([('300,000','samples per app'),('60','SVG charts per view'),('100','viewport sizes')]):
 x=48+510*i
 d.rounded_rectangle((x,432,x+480,650),22,'#171e30')
 text(x+30,466,k,60,colors[i],True)
 text(x+32,565,v,29)
text(52,762,'Recorded browser frames with Linux process measurements',30)
text(52,825,'Software graphics via SwiftShader. Hardware GPU usage is unavailable.',26,muted)
hold(4)
for i,l in enumerate(logs):
 a=l['start']
 rawshots=l['shots']
 startup=[s for s in rawshots if s['time']<l['ready']['time']]
 shots=startup[::max(1,(len(startup)+9)//10)]+rawshots[len(startup):]
 for idx,b in enumerate(shots):
  frame()
  color=colors[i]
  text(44,122,names[i],44,color,True)
  elapsed=(b['time']-l['start']['time'])/1000
  changes=sum(s['time']<=b['time'] for s in l['steps'])
  phase=('Loading in batches of 10' if i==0 else 'Loading') if b['time']<l['ready']['time'] else f'{changes} / 6 changes verified'
  if b['time']>l['after']['time']:phase='Desktop views'
  text(760,140,phase,26)
  shot=Image.open('capture/'+modes[i]+'/'+b['file'])
  im.paste(shot.resize((1104,690),Image.Resampling.LANCZOS),(44,210))
  dt,bc,sc,gc=stats(a,b)
  d.rounded_rectangle((1172,210,1556,900),18,'#171e30')
  for j,(k,v) in enumerate([('Elapsed',f'{elapsed:.1f} s'),('CPU • browser + dev',f'{(bc+sc)*100/dt:.0f}%'),('Browser RAM',f'{b["ram"]:.0f} MiB'),('Dev server RAM',f'{b["serverRam"]:.0f} MiB'),('GPU process • CPU',f'{gc*100/dt:.0f}%'),('Hardware GPU','Unavailable')]):
   y=232+109*j
   text(1200,y,k,22,muted)
   text(1200,y+32,v,34,color if j in (1,2) else white,True)
  text(44,936,'Time-lapse  /  CPU per sample, 100% = one core  /  RAM measured as PSS  /  GPU process included in browser',22,muted)
  hold(0.7 if idx<len(shots)-1 else 1.4)
  a=b
frame()
text(44,130,'What changed across 100 sizes?',52,white,True)
for i,l in enumerate(logs):
 x=616+i*325
 text(x,265,['Independent','Sync all','Visible only'][i],31,colors[i],True)
 for j,v in enumerate(summary(l)):text(x,348+j*70,v,30,white,True)
for j,k in enumerate(['Ready after','Startup CPU time','Six changes • CPU time','Browser RAM before clicks','Dev RAM before clicks','GPU process CPU time¹','Mounted after scroll']):
 text(48,348+j*70,k,28,muted)
text(48,868,'¹ Startup + six changes. Software graphics only. CPU totals include browser and dev server.',22,muted)
text(48,916,'Visible only rebuilds offscreen views on demand. One recorded run per mode.',22,colors[1])
hold(9)
ff.stdin.close()
assert ff.wait()==0
