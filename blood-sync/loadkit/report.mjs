import {readFileSync,writeFileSync} from 'node:fs'
const runs=[
  ['Mixed · 1M','One million logical users on 64 shared sockets. Each batch carried 100 users. A disposable in-memory app checked chat messages, document lines, game moves and cursor positions.','mixed1'],
  ['Blood · TLS','10,000 dedicated TLS sockets with individual bearer credentials on the Blood SQLite gateway. Each user submitted one chat message and verified its durable receipt. This test ran before the shared-commit changes.','blood1'],
  ['Movement · 1k','One independent socket per user on the reference app. Each player made five moves and sent four cursor positions.','socket1'],
  ['HTTP · smoke test','Two workers issued one request per update. A disposable app advanced a version counter twice per user.','http1']
].map(([label,note,name])=>[label,note,JSON.parse(readFileSync('results/'+name+'-summary.json'))])
writeFileSync('report.html',readFileSync('report-template.html','utf8').replace('/*RUN_DATA*/',()=>JSON.stringify(runs).replaceAll('<','\\u003c')))
