from PIL import Image,ImageDraw,ImageFont
import json,subprocess,statistics,functools
colors=['#ffac80','#71f1c8','#baa6ff']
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
ff=subprocess.Popen(['ffmpeg','-loglevel','error','-y','-f','rawvideo','-pix_fmt','rgb24','-s','1600x1000','-r','10','-i','-','-c:v','libx264','-preset','veryfast','-threads','2','-crf','17','-pix_fmt','yuv420p','-movflags','+faststart','../eco.mp4'],stdin=subprocess.PIPE)
def hold(t):
 raw=im.tobytes()
 for _ in range(round(t*10)):ff.stdin.write(raw)
def load(path):
 return json.load(open(path+'/log.json'))
path='measure/changes/eco'
l=load(path)
def share(a,b):
 dt,c,s,g=stats(a,b)
 return 50*(c+s)/dt
for i,b in enumerate(l['shots']):
 frame()
 a=l['start'] if i==0 else l['shots'][i-1]
 text(44,125,'Eco   /   100 synchronized views',42,colors[1],True)
 text(917,143,['Dashboard ready',f'Change {i} of 6','Scrolled to desktop'][0 if i==0 else 2 if i==7 else 1],26)
 im.paste(Image.open(path+'/'+b['file']).resize((1104,690),Image.Resampling.LANCZOS),(44,210))
 d.rounded_rectangle((1172,210,1556,900),18,'#171e30')
 for j,(k,v) in enumerate([('Time since launch',f"{(b['time']-l['start']['time'])/1000:.1f} s"),('CPU • interval mean',f'{share(a,b):.1f}%'),('Browser RAM',f"{b['ram']:.0f} MiB"),('Dev server RAM',f"{b['serverRam']:.0f} MiB"),('Hardware GPU','Unavailable')]):
  text(1200,249+126*j,k,23,muted)
  text(1200,286+126*j,v,36,colors[1] if j==1 else white,True)
 text(44,936,'State-by-state replay   /   Browser + dev server share one CPU   /   100% = both CPUs   /   RAM as PSS',23,muted)
 hold(1.6 if i in (0,7) else 1.1)
frame()
text(44,140,'How much CPU did six changes take?',53,white,True)
for x,name in zip([50,695,982,1290],['Run','Ready','CPU time','Avg CPU']):
 text(x,300,name,30,muted,True)
for n,(name,p) in enumerate([('Previous video','capture/sync'),('Eco • periodic capture','measure/recorded/eco'),('Eco • one shot per state',path),('Eco • no recording','measure/plain/eco')]):
 log=load(p)
 dt,c,s,g=stats(log['before'],log['after'])
 startup=stats(log['start'],log['ready'])[0]
 for x,v in zip([50,695,982,1290],[name,f'{startup:.2f} s',f'{c+s:.2f} s',f'{(c+s)*50/dt:.1f}%']):
  text(x,395+100*n,v,34,colors[1] if n==2 else white,True)
text(50,835,'All 100 views stayed mounted. Eco skips offscreen rendering and shares one CPU with Next.js.',26,muted)
text(50,891,'Single runs include 900 ms pauses. CPU percentages use the full two-core quota.',26,muted)
hold(8)
ff.stdin.close()
assert ff.wait()==0
