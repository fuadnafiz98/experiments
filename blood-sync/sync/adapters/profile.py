"""Measure the native workers separately from the benchmark + adapter runtime."""
import json, psutil, subprocess, time, sys
from pathlib import Path
p=subprocess.Popen(['node',*sys.argv[1:],'bench.mjs'],cwd=Path(__file__).parent,stdout=subprocess.PIPE,text=True)
parent=psutil.Process(p.pid)
peak={1:0,2:0}
driver=0
while p.poll() is None:
    try:
        children=parent.children()
        driver=max(driver,parent.memory_full_info().pss)
        if len(children) in peak:
            peak[len(children)]=max(peak[len(children)],sum(c.memory_full_info().pss for c in children))
    except psutil.NoSuchProcess:
        pass
    time.sleep(.025)
if p.wait()!=0:sys.exit(1)
print(json.dumps(dict(metrics=[json.loads(line) for line in p.stdout],
                      workerPeakMiB={k:round(v/1048576,2) for k,v in peak.items()},
                      driverPeakMiB=round(driver/1048576,2))))
