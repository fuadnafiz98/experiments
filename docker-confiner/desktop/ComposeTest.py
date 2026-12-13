"""Measure eight-service Compose startup with different concurrency limits."""
import csv, subprocess, sys, tempfile, time, uuid
from pathlib import Path
from LoadTest import IMAGE

def trial(project, jobs):
    prefix=['docker','compose','--project-directory',project,'-p','confiner'+uuid.uuid4().hex,'--parallel',str(jobs)]
    def run(*args):
        return subprocess.check_output(prefix+list(args),timeout=120,text=True)
    try:
        start=time.perf_counter()
        run('up','-d','--pull','never')
        elapsed=time.perf_counter()-start
        assert len(run('ps','--status','running','-q').splitlines())==8
        return round(elapsed,3)
    finally:
        run('down','--timeout','1')

with tempfile.TemporaryDirectory() as folder:
    Path(folder,'compose.yaml').write_text('services:\n'+''.join(
        f'  test{i}:\n    image: {IMAGE}\n    network_mode: none\n    read_only: true\n    command: ["sleep","90"]\n' for i in range(8)))
    writer=csv.writer(sys.stdout,lineterminator='\n')
    writer.writerow(['parallel','startup_s'])
    for jobs in (1,4,8,4,8,1,8,1,4):
        writer.writerow([jobs,trial(folder,jobs)])
        sys.stdout.flush()
