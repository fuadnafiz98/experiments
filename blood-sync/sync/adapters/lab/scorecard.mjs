import {readFileSync,writeFileSync} from 'node:fs'
import assert from 'node:assert/strict'
const read=name=>readFileSync(new URL('./results/'+name,import.meta.url),'utf8')
const json=name=>JSON.parse(read(name+'.json'))
const rows=['control','tuned','adaptive','repeat','third'].map(name=>{
  const r=JSON.parse(read(name+'.jsonl').trim().split('\n').at(-1))
  assert.ok(r.passed&&r.users===10000&&r.delivered===390000)
  return [r.peak/1048576,...r.deliveryMs,r.avgCores,r.stats.overload]
})
const labels=['Baseline','Fixed batches','Adaptive 1','Adaptive 2','Adaptive 3']
const medians=rows[0].map((_,i)=>rows.slice(2).map(row=>row[i]).sort((a,b)=>a-b)[1])
const load=json('native-app'),summary=json('native-summary')
assert.ok(summary.passed&&load.verifiedAfterReopen===5000000)
const metrics=['Peak RSS · MiB','Delivery p50 · ms','Delivery p95 · ms','Delivery p99 · ms','CPU · cores','Overload retries']
const rounded=(x,i)=>x.toFixed(i===4?3:i===0?1:0)
const table=(heads,items)=>'<div class="scroll"><table><thead><tr>'+heads.map(h=>'<th>'+h+'</th>').join('')+'</tr></thead><tbody>'+items.map(row=>'<tr>'+row.map(v=>'<td>'+v+'</td>').join('')+'</tr>').join('')+'</tbody></table></div>'
const column=i=>rows.slice(2).map(r=>r[i])
const range=i=>[Math.min(...column(i)),Math.max(...column(i))].map(x=>rounded(x,i)).join('–')
const overview=metrics.map((m,i)=>({metric:m,control:rows[0][i],median:medians[i],range:range(i)}))
writeFileSync(new URL('./results/profile.json',import.meta.url),JSON.stringify(overview,null,2))
const charts=metrics.map((metric,i)=>'<div id="chart'+i+'" class="chart" '+(i===2?'':'hidden')+'>'+rows.map((row,j)=>'<div class="bar"><span>'+labels[j]+'</span><div><i style="width:'+row[i]*100/Math.max(...rows.map(r=>r[i]))+'%"></i></div><b>'+rounded(row[i],i)+'</b></div>').join('')+'</div>').join('')
const html=`<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Blood Sync · Load and recovery</title>
<style>
*{box-sizing:border-box}body{margin:auto;padding:36px 5vw 64px;max-width:1180px;background:#f6f7fa;color:#192338;font:16px/1.53 system-ui,sans-serif}
header{display:flex;justify-content:space-between;align-items:center}header b{letter-spacing:2px;color:#4331a6}header span{font-size:13px;border:1px solid #d5d9ea;border-radius:20px;padding:4px 12px}
h1{font-size:clamp(34px,5vw,56px);line-height:1.04;letter-spacing:-.05em;margin:40px 0 16px}p{color:#515e73;max-width:860px}h2{font-size:22px;margin:0 0 8px;letter-spacing:-.6px}
section,.stats div{padding:24px;border:1px solid #e1e4eb;border-radius:18px;background:white;margin:20px 0}
.stats{display:grid;grid-template-columns:repeat(3,1fr);gap:16px}.stats div{margin-bottom:0}.stats strong{display:block;font-size:34px;letter-spacing:-1px}.stats small{color:#54607a}
.bar{display:grid;grid-template-columns:115px 1fr 65px;align-items:center;gap:12px;margin:14px 0;font-size:14px}.bar div{border-radius:8px;background:#f0f3f8}.bar b{text-align:right;font-variant-numeric:tabular-nums}i{display:block;background:#008371;height:17px;border-radius:6px}.bar:first-child i{background:#5745bc}.bar:nth-child(2) i{background:#aaa2d9}
select{font:inherit;padding:8px;border-radius:9px;color:#413591;background:#f5f4fe;border:1px solid #e1dff6;margin-bottom:8px}
.scroll{overflow:auto}table{border-collapse:collapse;font-size:14px;width:100%;text-align:right;font-variant-numeric:tabular-nums;white-space:nowrap}td,th{padding:11px 8px;border-bottom:1px solid #edf0f5}td:first-child,th:first-child{text-align:left}th{font-size:12px;color:#52617c}
li{margin:12px 0}footer{font-size:14px;color:#54607a}@media(max-width:680px){.stats{grid-template-columns:1fr;gap:8px}.stats div,section{padding:15px}.stats div{margin:0}.bar{grid-template-columns:86px 1fr 48px;gap:6px;font-size:12px}}
</style><header><b>BLOOD SYNC</b><span>Local test report</span></header>
<h1>Load and recovery</h1><p>All three final runs delivered 390,000 notifications to 10,000 TLS connections. The largest remaining issue is the variation in delivery latency during bursts.</p>
<div class="stats"><div>Gateway peak RSS<strong>${rounded(medians[0],0)} MiB</strong><small>Median · ${range(0)} MiB range</small></div><div>Delivery p95<strong>${medians[2]} ms</strong><small>Median · ${range(2)} ms range</small></div><div>Gateway and workers<strong>${rounded(medians[4],4)} cores</strong><small>Median of mean CPU usage</small></div></div>
<section><h2>10,000 concurrent connections</h2><p>100 rooms, one writer per room, 3,900 commits, 500 planned reconnects and 100 forced refusals per run. Each measurement lasted about 30 seconds after setup.</p>
<select aria-label="Metric" onchange="document.querySelectorAll('.chart').forEach((el,i)=>el.hidden=i!==this.selectedIndex)">${metrics.map((v,i)=>'<option '+(i===2?'selected':'')+'>'+v+'</option>').join('')}</select>
${charts}
${table(['Profile','MiB','p50 ms','p95 ms','p99 ms','CPU cores','Overload'],rows.map((r,j)=>[labels[j],...r.map(rounded)]))}
<p>Baseline used the original gateway and default Node heap. Fixed and adaptive runs used shared handlers, a bounded heap and two allocator arenas. RSS is sampled every 250 ms and excludes the generator and native workers. The experiment changes several variables together. It cannot isolate each change’s effect.</p></section>
<section><h2>One million logical users</h2><p>Four generators shared 64 loopback sockets. Blood persisted 50,000 records in four SQLite shards. The verifier reopened the shards and checked five million values. Cursor traffic stayed ephemeral.</p>
${table(['Workload','Verified actions','p50 ms','p95 ms','p99 ms'],summary.phases.map(p=>[p.name,p.verified.toLocaleString('en-US'),...p.latencyMs]))}
<p>Latency is the batch round trip, weighted by logical actions. This benchmark uses a synthetic reference application connected to native storage. Independent TLS sessions require a separate distributed run.</p></section>
<section><h2>Failure testing</h2><ul><li>32 browser schedules and 32 gateway schedules each reproduced twice. A deliberately broken retry reduced from eight inputs to one lost receipt.</li><li>CI seed 482017 passed locally, including ${json('ci/mutation').killed} targeted mutations. Hosted execution remains unverified.</li><li>PostgreSQL primary termination recovered in ${json('ha').recoveryMs} ms. The split drill took ${json('split').recoveryMs} ms. Both primary processes refused writes during the dual-primary interval without a synchronous standby.</li></ul></section>
<footer>One Linux host · two CPU cores · synthetic data · loopback networking. Independent failure domains, physical packet loss and sustained production capacity remain unverified.</footer></html>`
writeFileSync(new URL('./results/scorecard.html',import.meta.url),html)
