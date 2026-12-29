import {readFileSync} from 'node:fs'
import {basename} from 'node:path'
for(const file of process.argv.slice(2)){
  const rows=readFileSync(file,'utf8').trim().split('\n').map(l=>JSON.parse(l)),name=basename(file,'.jsonl')
  if(rows.some(r=>r.failed)){console.log(name,'FAILED');continue}
  const all=rows.flatMap(r=>r.bursts.map(b=>b.scheduledMs[1]))
  console.log(name,'p95',Math.min(...all),'to',Math.max(...all),'core ms',rows.map(r=>r.coreMsPerRound).join('/'),'memory MiB',Math.max(...rows.map(r=>r.memoryPeakMiB)),'join ms',rows.map(r=>r.joinMs).join('/'))
  rows[0].regions?.forEach((r,i)=>console.log('   ',r.path.padEnd(12),...['p50','p95','p99'].flatMap((q,k)=>[q,Math.max(...rows.map(x=>x.regions[i].ms[k]))])))
}
