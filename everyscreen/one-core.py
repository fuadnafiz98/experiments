"""Start this dev server and an isolated Chromium window on one Linux CPU."""
import os
import signal
import subprocess
import sys
import tempfile
import time
import json

core = min(os.sched_getaffinity(0))
os.sched_setaffinity(0, {core})
print(f'Everyscreen shares logical CPU {core} across Next.js and Chromium', flush=True)
if len(sys.argv)>1:
    os.execvp(sys.argv[1], sys.argv[1:])

url = 'http://127.0.0.1:3111/everyscreen.html?path=/load&count=100&zoom=40%25&mode=eco'
server = subprocess.Popen(['npm','run','dev'], start_new_session=True)
try:
    for _ in range(300):
        if server.poll() is not None:
            raise SystemExit('Dev server exited')
        try:
            with open('.next/everyscreen-ready.json') as marker:
                info = json.load(marker)
            if os.getpgid(info['pid']) == server.pid:
                break
        except (OSError, ValueError):
            pass
        time.sleep(.5)
    else:
        raise SystemExit('Server did not start')
    with tempfile.TemporaryDirectory(prefix='everyscreen-') as profile:
        subprocess.run([os.environ.get('CHROME','chromium'), '--no-first-run',
                        '--user-data-dir='+profile, '--app='+url], check=True)
finally:
    if server.poll() is None:
        os.killpg(server.pid,signal.SIGTERM)
        server.wait()
