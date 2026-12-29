"""Generate a self-contained, offline release report from the checked-in runs."""
import json
from pathlib import Path
from html import escape

root = Path(__file__).resolve().parent
results = root / 'results'
drill = json.loads((results / 'failover-final.json').read_text())
runs = [
    ('sliced', 'Paced · current', 'Batched room commits with bounded notification slices. Check server commit time separately from subscriber delivery.'),
    ('retry-burst', 'Burst · retries', 'Tenfold burst with retries enabled. This run triggered zero retries, so a separate fault injection test covers that path. Latency includes retry time. The earlier failed test was still draining during setup and part of this test.'),
    ('sliced-burst', 'Burst · stalled', 'The original driver stalled when a pending request was rejected. Latencies cover received events only. The run overlapped setup of the retry trial during its drain.'),
    ('shared', 'Shared commits', 'Room-local receipts across shared SQLite commits. Broadcasts still ran synchronously.'),
    ('admission', 'Handshake queue', 'Bounded TCP handshake staging before TLS.'),
    ('paced-final', 'Earlier baseline', 'Session cleanup enabled. Check heartbeat membership after 500 reconnects.'),
    ('paced-v2', 'Paced · v2', 'Shared buffers and staggered heartbeat. Closed peers remained on the heartbeat schedule in this revision.'),
    ('paced', 'Paced · first', 'Initial proxy run, before the staggered heartbeat.'),
    ('nominal-loss', 'Loss only', 'Direct connections. Receiver delay estimates excluded.'),
    ('tls120', '10× bursts', 'Outbox queues bursts and respects one outstanding request. No packet loss injected.'),
    ('tls90', 'Overload', 'Earlier exploratory run. Concurrent writes from one session received busy responses. This failed run is retained for comparison.')
]

def bucket(hist):
    total = sum(v for _, v in hist)
    n = prev = 0
    for limit, count in hist:
        n += count
        if n * 100 >= 99 * total:
            return f'({prev}, {limit}] ms'
        prev = limit
    raise ValueError('bad histogram')

style = """
*{box-sizing:border-box}body{margin:auto;max-width:1100px;padding:4vw;color:#132d30;background:#f1f3ee;font:16px/1.53 system-ui,sans-serif}
header,footer,.row{display:flex;flex-wrap:wrap;justify-content:space-between;align-items:center;gap:12px}
header,footer{font:600 13px monospace;letter-spacing:.08em}header span{background:#ffe5bd;color:#822e0e;padding:9px 14px;border-radius:4px}
h1{font-size:clamp(34px,6vw,67px);line-height:1.04;letter-spacing:-.05em;margin:40px 0 14px}
p{max-width:78ch;margin:12px 0 20px}h2{font-size:23px;margin:20px 0 10px}small{font-size:14px;color:#40585b}
nav{display:flex;flex-wrap:wrap;gap:6px;margin:26px 0 12px}
label{cursor:pointer;background:#dfe6e1;padding:9px 13px;border-radius:5px;font-size:14px;font-weight:600}
input{position:absolute;opacity:0;width:1px}input:checked+label{background:#113f41;color:white}input:focus-visible+label{outline:3px solid #00957c}
article{display:none;background:white;padding:clamp(14px,3vw,34px);border:1px solid #d5deda;border-radius:10px}
.tiles{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:16px;margin:24px 0}
b{display:block;font-size:26px;letter-spacing:-.035em;font-variant-numeric:tabular-nums}
table{width:100%;border-collapse:collapse;font-size:15px;font-variant-numeric:tabular-nums}
td,th{padding:10px 6px;text-align:right;border-bottom:1px solid #e1e9e4}td:first-child,th:first-child{text-align:left}
.good{color:#00634f}.warn{color:#a0390f}.track{background:#e5efeb;height:10px;border-radius:2px;min-width:60px}.track div{background:#0b796d;height:100%}
details{margin:18px 0}summary{cursor:pointer;font-weight:650}li{margin:8px 0}footer{margin-top:30px;border-top:1px solid #bed2ce;padding-top:20px}
@media(max-width:500px){table{font-size:12px}td,th{padding:8px 2px}.tiles{grid-template-columns:1fr 1fr}b{font-size:21px}}
"""
nav, panels = [], []
for i, (name, title, note) in enumerate(runs):
    lines = (results / (name+'.jsonl')).read_text().splitlines()
    d = json.loads(lines[-1])
    s = d['stats']
    hist = s['commitMs']
    style += f'main:has(#r{i}:checked) #p{i}'+'{display:block}'
    checked = ' checked' if i == 0 else ''
    nav.append(f'<input type=radio name=run id=r{i}{checked}><label for=r{i}>{title}</label>')
    passed = '<strong class=good>Delivery check passed</strong>' if d['passed'] else '<strong class=warn>Delivery check failed</strong>'
    tiles = [('Recipient deliveries',f"{d['delivered']:,}"), ('Gateway peak',f"{d['peak']/2**20:.1f} MiB"),
             ('Avg. server cores',f"{d['avgCores']:.3f}"),('Commit p99 bucket',bucket(hist))]
    cards = ''.join(f'<div><small>{key}</small><b>{val}</b></div>' for key,val in tiles)
    counts = [('Offered',d['offered']),('Admitted',s['admitted']),('Committed',s['committed']),('Acknowledged',d['ack']),('Delivered',d['delivered'])]
    if 'attempts' in d:
        counts[1:1]=[('Wire attempts',d['attempts']),('Retries',d['retries'])]
    counts.append(('Rejected attempts',s['rejected']))
    rates = ''.join(f"<tr><td>{label}</td><td>{v:,}</td><td>{v/d['elapsed']:,.1f}</td></tr>" for label,v in counts)
    def row(label, values):
        return f'<tr><td>{label}</td>'+''.join(f'<td>{v:,} ms</td>' for v in values)+'</tr>'
    latency = row('All recipients',d['deliveryMs'])
    if d.get('link') == 'paced TLS':
        latency += row('500 paced recipients',d['profileMs'])
    peak = max(v for _,v in hist)
    bars = ''.join(f'<tr><td>≤ {limit} ms</td><td style="width:60%"><div class=track><div style="width:{v/peak:.3%}"></div></div></td><td>{v:,}</td></tr>' for limit,v in hist)
    heart = f" · {s['heartbeatPeers']:,} heartbeat peers" if 'heartbeatPeers' in s else ''
    panels.append(f"""<article id=p{i}><div class=row>{passed}<small>{d['elapsed']:.1f} s measured · {json.loads(lines[0])['setupMs']/1000:.1f} s setup</small></div>
    <div class=tiles>{cards}</div><p>{escape(note)}</p>
    <h2>Submit to receipt by recipient</h2><table><tr><th>Population</th><th>p50</th><th>p95</th><th>p99</th></tr>{latency}</table>
    <h2>Traffic</h2><table><tr><th>Stage</th><th>Count</th><th>Per second</th></tr>{rates}</table>
    <p><small>{d['errors']:,} errors · {d['unexpectedClose']} unexpected closes · {d['reconnects']} reconnects · {d.get('dropped',0)} packet drops{heart}</small></p>
    <details><summary>Queue and commit histogram</summary><p>Each row counts writes above the preceding bound through the listed bound. Empty buckets are shown for completeness. The nominal p99 goal is under 100 ms.</p><table>{bars}</table></details></article>""")
html = f"""<!doctype html><html lang=en><meta charset=utf-8><meta name=viewport content="width=device-width, initial-scale=1"><title>Blood Sync · Release checks</title><style>{style}</style>
<header>BLOOD SYNC / RELEASE CHECKS<span>HOLD PUBLIC LAUNCH</span></header>
<main><h1>10,000 TLS connections</h1><p>100 rooms of 100 users. One writer in each room sends a 256-byte update every second at nominal load. Select a recorded run to inspect its results.</p>
<nav aria-label="Recorded runs">{''.join(nav)}</nav>{''.join(panels)}
<h2>What still blocks launch</h2><ul>
<li><strong>Capacity.</strong> Confirm commit p99 below 100 ms in repeated runs under representative load. Gateway memory exceeds the 128 MiB comparison point. Repeat with a separate generator, server cgroup monitoring, room skew and a 24-hour soak.</li>
<li><strong>Failover.</strong> The single-host PostgreSQL drill recovered {drill['receiptsRecovered']} receipts and resumed TLS in a {drill['recoveryMs']/1000:.3f} s exercise. Verify external fencing, power loss, split networks and promotion on independent hosts.</li>
<li><strong>Recovery and access.</strong> Exercise immutable backup recovery in another AWS account. Only the emulator was tested. Integrate identity lifecycle management, rotate keys and rehearse rollback.</li></ul>
<details open><summary>Measurement scope</summary><p>Node gateway and two Blood SQLite workers shared a two-core host with the generator. CPU includes gateway and workers during load. Peak RSS samples the gateway alone every 250 ms, including setup. Kernel sockets, workers and clients require additional memory.</p>
<p>Delivery includes the writer queue and stops at receipt of a WebSocket event. Client disk application is tested separately. The test pauses 5% of readers periodically and reconnects 5% after pending deliveries drain. On loss runs a private network namespace drops every hundredth inbound TCP packet with PSH set on the server port.</p>
<p>Paced runs route 500 recipients through a 64 kbit/s proxy with 200 ms delay per direction. The writer is direct. This is a local approximation, and only the paced rows measure those recipients separately. Short trials cannot establish a capacity guarantee.</p></details></main>
<footer>PRIVATE SYNTHETIC PILOT <span>SQLITE / TLS 1.3</span></footer></html>"""
(root / 'report.html').write_text(html)
