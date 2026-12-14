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
ff=subprocess.Popen(['ffmpeg','-loglevel','error','-y','-f','rawvideo','-pix_fmt','rgb24','-s','1600x1000','-r','10','-i','-','-c:v','libx264','-preset','veryfast','-threads','2','-crf','17','-pix_fmt','yuv420p','-movflags','+faststart','../everyscreen-dev.mp4'],stdin=subprocess.PIPE)
def hold(t):
 raw=im.tobytes()
 for _ in range(round(t*10)):ff.stdin.write(raw)
from pathlib import Path
tests=[
 ('Vercel · Redux / App Router','timing/redux',None),
 ('Vercel · TypeScript / Pages Router','timing/pages',None),
 ('Forma / App Router','journeys/store',[0,1,7,9,10]),
 ('Relay / App Router','journeys/ops',[0,2,4,7])
]
frame()
text(45,180,'100 views in Next.js development',67,white,True)
text(49,300,'22 page transitions    /    4 apps    /    3-second limit per click',36,colors[1])
checkout=json.load(open('journeys/store/log.json'))[9]['ms']
baseline=json.load(open('timing/baseline/store.json'))[9]['ms']
for i,(label,value) in enumerate([('Original checkout',baseline),('Prepared checkout',checkout)]):
 y=462+150*i
 text(50,y,label,32,white)
 d.rounded_rectangle((500,y,500+value/10,y+45),10,colors[i])
 text(524+value/10,y,str(value)+' ms',28,white,True)
text(50,838,'Dev compilation moved to startup. The bundled server prepared ten endpoints in 19.58 s.',27,muted)
text(50,899,'Webpack   /   Recorded checkpoints   /   Initial loads timed separately',24,muted)
hold(4)
rows=[]
for name,folder,selection in tests:
 data=json.loads(Path(folder,'log.json').read_text())
 log=data if selection else data['log']
 transitions=[r['ms'] for r in log if r['routeChange']]
 rows.append((name,len(transitions),max(transitions),log[0]['ms']))
 for i in selection or range(len(log)):
  row=log[i]
  frame()
  text(44,125,name,39,white,True)
  text(1140,133,'100 views verified',30,colors[1],True)
  shot=Image.open(Path(folder,str(i)+'.jpg'))
  im.paste(shot.resize((1104,720),Image.Resampling.LANCZOS),(44,202))
  d.rounded_rectangle((1172,202,1556,923),18,'#171e30')
  duration=row['ms']
  title='Page transition' if row['routeChange'] else 'State change' if i else 'Initial load'
  text(1200,248,title,29,white,True)
  text(1200,326,f'{duration/1000:.3f} s',51,colors[1] if i and duration<3000 else colors[0],True)
  if i:
   d.rounded_rectangle((1200,425,1520,441),8,'#394257')
   d.rounded_rectangle((1200,425,1200+max(8,min(320,320*duration/3000)),441),8,colors[1])
   text(1200,463,'3 second limit',22,muted)
  else:text(1200,437,'Separate from clicks',22,muted)
  for k,(label,value) in enumerate([('Route',row['path']),('Source viewport',row['size']),('Verified text',row.get('text') or row.get('state'))]):
   text(1200,535+k*118,label,21,muted)
   text(1200,570+k*118,str(value).replace(' 👋',''),23,white,True)
  text(44,949,'Recorded checkpoints   /   1 Next.js session + 99 mirrors   /   Prepared dev routes   /   Playback speed varies',22,muted)
  hold(1.6)
frame()
text(44,135,'Page transitions in development',53,white,True)
for x,name in zip([50,800,1020,1290],['Application','Clicks¹','Slowest','Initial load']):
 text(x,282,name,27,muted,True)
for j,(name,n,ms,initial) in enumerate(rows):
 for x,v in zip([50,800,1020,1290],[name,str(n),f'{ms/1000:.3f} s',f'{initial/1000:.2f} s']):
  text(x,380+j*100,v,29,colors[1] if x==1020 else white,True)
text(48,838,'¹ Route changes only. Initial loads and server preparation are timed separately.',25,muted)
text(48,901,'One recorded pass per app. Results depend on compilation, data fetching and hardware.',24,muted)
hold(6)
ff.stdin.close()
assert ff.wait()==0
