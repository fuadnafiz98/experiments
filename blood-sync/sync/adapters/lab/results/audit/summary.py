import collections,json,os,re
here=os.path.dirname(os.path.abspath(__file__))+'/'
def rows(name):
    for line in open(here+name):
        if line[0]=='{':yield json.loads(line)
def show(values,digits):
    a,b=(f'{v:,.{digits}f}' for v in (min(values),max(values)))
    return a if a==b else a+' to '+b
def time(v):
    return show([x/1000 for x in v],2)+' s' if min(v)>=1000 else show(v,1 if max(v)<9.95 else 0)+' ms'
def group(name,key):
    g=collections.defaultdict(list)
    for r in rows(name):
        if r.get('failed') or r.get('discarded') or 'flush50' in r:g['left out'].append(r)
        else:g[key(r)].append(r)
    return g
fixed=group('direct/systems.jsonl',lambda r:r.get('label') or r['name'])
first=group('systems.jsonl',lambda r:r.get('label') or r['name'])
print('\nSYSTEMS after the SDK fix; others as measured')
every={**{k:v for k,v in first.items() if not re.match('sdk|shipped',k)},**{k+'*':v for k,v in fixed.items()},**{k+' (old SDK)':v for k,v in first.items() if re.match('sdk|shipped',k)}}
every['yjs']+=every.pop('yjs*')
for k,v in sorted(every.items(),key=lambda i:max(r.get('p95',0) for r in i[1])):
    col=lambda q:[r[q] for r in v]
    lost=sum(r['expected']-r['got'] for r in v)
    saved=[r['saved95'] for r in v if r.get('saved95')]
    print('|',k,'|',len(v),'|',time(col('p50')),'|',time(col('p95')),'|',show([100*c for c in col('cores')],0)+'%','|',f"{max(col('peak')):,.0f} MiB",'|','lost',lost,'| saved p95',time(saved) if saved else '-','| client',show([100*c for c in col('busiestClient')],0))
for f in ('crowd','change','race'):
    print('\n'+f.upper())
    for k,v in sorted(group(f+'.jsonl',lambda r:(r['conns'],r['rate'],r.get('label') or r['name'],r['cipher'])).items(),key=str):
        if k=='left out':print(k,len(v));continue
        col=lambda q:[r[q] for r in v]
        print('|',*k,'|',len(v),'|',show(col('p50'),2),'|',show(col('p95'),1),'ms |',show(col('p95'),2),'|',show(col('core'),0)+'%','|',show(col('idle'),0),'|',show(col('idleKernel'),0),'MiB | lost',sum(r['expected']-r['got'] for r in v))
print('\nLANGUAGES')
g=group('languages.jsonl',lambda r:(r['name'],r['rate']))
for n in ('blood-tasks','rust-tasks','rust-tuned','go','go-epoll','blood-ring','rust-ring'):
    top,busy,wait=(g[n,r] for r in (0,50000,20000))
    own=lambda v,q='ownMs':show([r[q]*1000/r['sent'] for r in v],1)
    print('|',n,'|',show([round(r['perSecond'],-3) for r in top],0),'|',own(busy),'|',own(wait),'| all',own(busy,'coreMs'),'/',own(wait,'coreMs'),'|',show([r['idleRss'] for r in busy],1),'|',show([r['idleCgroup'] for r in busy],1),'MiB |',len(top),len(busy),len(wait),'bad',sum(r['bad'] for r in top+busy+wait))
print('\nCRASHES')
for m in '01':
    v=[r for r in rows('crashes.jsonl') if r['mode']==m]
    for w in (0,1):
        x=[r for r in v if bool(r['workerKills'])==w];print('mode',m,'worker' if w else 'server',*(f'{q} {sum(r[q] for r in x)}' for q in ('kills','ackedLost','shownThenLost','edits')))
