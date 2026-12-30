import collections,json,os
here=os.path.dirname(os.path.abspath(__file__))
def show(file,key,fields):
    rows=collections.defaultdict(list);bad=collections.Counter()
    for line in open(os.path.join(here,file)):
        try:row=json.loads(line)
        except ValueError:bad['unreadable']+=1;continue
        if row.get('failed') or row.get('discarded'):bad[str(row.get('name'))+(' failed' if row.get('failed') else ' discarded')]+=1;continue
        rows[key(row)].append(row)
    print(file,dict(bad))
    for name,runs in sorted(rows.items()):
        out=[]
        for f in fields:
            values=[r[f] for r in runs if isinstance(r.get(f),(int,float))]
            if values:out.append(f'{f} {min(values):.4g}-{max(values):.4g}')
        print(' ',name,len(runs),' '.join(out))
if __name__=='__main__':
    show('chromium.jsonl',lambda r:r['label'],['screen50','screen95','pushed50','savedFirstScreen50','savedFirstScreen95','missing'])
    show('systems.jsonl',lambda r:r.get('label') or r['name'],['p50','p95','saved95','cores','peak'])
    show('crowd.jsonl',lambda r:(r['rate'],r['name']),['p50','p95','p99','core','idleKernel','peak'])
