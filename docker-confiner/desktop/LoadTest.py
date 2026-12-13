"""Run on a dedicated Linux Docker engine with >= 4 GiB available."""
import csv, subprocess, time, uuid, statistics, sys
from concurrent.futures import ThreadPoolExecutor

IMAGE='alpine:3.22@sha256:49340b346798875b5592e5d420241f2f9cfba5f47e62ebb1446a1b34734e898f'
FMT='{{.ID}}|{{.Names}}|{{.State}}|{{.Status}}|{{.Image}}|{{.Ports}}'
def docker(*args):
    return subprocess.check_output(['docker',*args],text=True,timeout=90).strip()

def trial(n,size):
    label='confiner.bench='+uuid.uuid4().hex
    start=time.perf_counter()
    def launch(i):
        return docker('run','-d','--label',label,'--network','none','--read-only',
                      '--shm-size',str(size+8)+'m','--pids-limit','32',IMAGE,
                      'sh','-ec',f'dd if=/dev/zero of=/dev/shm/data bs=1M count={size} 2>/dev/null; echo ready; sleep 180')
    try:
        with ThreadPoolExecutor(max_workers=n) as pool:
            ids=list(pool.map(launch,range(n)))
        for cid in ids:
            while docker('logs',cid)!='ready':
                if time.perf_counter()-start>75 or docker('inspect','-f','{{.State.Running}}',cid)!='true':
                    raise RuntimeError('allocation failed')
                time.sleep(.1)
        ready=time.perf_counter()-start
        def digest(cid):
            return docker('exec',cid,'sha256sum','/dev/shm/data').split()[0]
        with ThreadPoolExecutor(max_workers=n) as pool:
            t=time.perf_counter()
            hashes=list(pool.map(digest,ids))
            elapsed=time.perf_counter()-t
        assert len(set(hashes))==1
        batch=[]; separate=[]
        for i in range(5):
            for grouped in ([True,False] if i%2==0 else [False,True]):
                t=time.perf_counter()
                lines=[]
                for key in (['label='+label] if grouped else ['id='+cid for cid in ids]):
                    lines+=docker('ps','-a','--no-trunc','--format',FMT,'--filter',key).splitlines()
                (batch if grouped else separate).append(1000*(time.perf_counter()-t))
                assert {x.split('|')[0] for x in lines}==set(ids)
        return [n,size,round(ready,3),round(elapsed,3),round(n*size/elapsed,1),round(statistics.median(batch),2),round(statistics.median(separate),2),hashes[0]]
    finally:
        owned=docker('ps','-aq','--filter','label='+label).split()
        if owned: docker('rm','-f',*owned)

if __name__=='__main__':
    out=csv.writer(sys.stdout,lineterminator='\n')
    out.writerow(['containers','MiB_each','ready_s','hash_s','aggregate_MiB_s','batch_ms','separate_ms','sha256'])
    for n,size in [(1,1024),(4,256),(8,256),(16,128)]:
        out.writerow(trial(n,size))
        sys.stdout.flush()
