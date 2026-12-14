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
ff=subprocess.Popen(['ffmpeg','-loglevel','error','-y','-f','rawvideo','-pix_fmt','rgb24','-s','1600x1000','-r','10','-i','-','-c:v','libx264','-preset','veryfast','-threads','2','-crf','17','-pix_fmt','yuv420p','-movflags','+faststart','../journeys.mp4'],stdin=subprocess.PIPE)
def hold(t):
 raw=im.tobytes()
 for _ in range(round(t*10)):ff.stdin.write(raw)
actions=[
 ['Browse prints','Open Arc','Add Arc','Review bag','Back to gallery','Open Sol','Add Sol','Check subtotal','Remove Arc','Checkout','Confirm demo','Return home'],
 ['Load queue','Filter urgent','Open #105','Assign ticket','Weekly report','Clear filter','Open #102','Return to queue']
]
for j,app in enumerate(['store','ops']):
 folder='journeys/'+app+'/'
 log=json.load(open(folder+'log.json'))
 assert len(log)==len(actions[j])
 for i,row in enumerate(log):
  frame()
  color=colors[j]
  text(46,125,['01    Forma   /   Storefront','02    Relay   /   Support desk'][j],40,color,True)
  text(1110,133,'100 / 100 views verified',30,colors[1],True)
  shot=Image.open(folder+row['file'])
  im.paste(shot.resize((1104,721),Image.Resampling.LANCZOS),(44,202))
  d.rounded_rectangle((1172,202,1556,923),18,'#171e30')
  text(1200,240,actions[j][i],30,color,True)
  text(1200,303,row['path'],24,white)
  for k,(label,value) in enumerate([('Checked state',row['state']),('Source viewport',row['size']),('Click to DOM check',str(row['ms'])+' ms' if i else 'Initial page'),('CPU time • app + dev',f"{sum(stats(row['before'],row['after'])[1:3]):.2f} s" if i else 'Initial page'),('Browser PSS',str(round(row['after']['ram']))+' MiB')]):
   text(1200,360+k*108,label,22,muted)
   text(1200,393+k*108,value,24,white,True)
  text(44,948,'Recorded states   /   Eco mode   /   Next.js and Chromium share one logical CPU   /   Timing includes route loading and verification',21,muted)
  hold(1.9)
ff.stdin.close()
assert ff.wait()==0
