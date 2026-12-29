// Run from a monitoring agent. The job exits nonzero on any failed gate.
import {readFileSync} from 'node:fs'
import https from 'node:https'
const {endpoint,certFile,metricsFile,maxRssMiB=128,maxBackupAgeSeconds=7200,requireDrill=true}=JSON.parse(readFileSync(process.argv[2]))
const token=readFileSync(metricsFile,'utf8').trim()
async function read(path){
  return new Promise((resolve,reject)=>{
    const req=https.get(new URL(path,endpoint),{ca:readFileSync(certFile),headers:{Authorization:'Bearer '+token}},r=>{
      let value=''
      r.on('data',d=>value+=d)
      r.on('end',()=>r.statusCode===200?resolve(value):reject(Error('health endpoint unavailable')))
    })
    req.setTimeout(5000,()=>req.destroy(Error('timeout')))
    req.on('error',reject)
  })
}
await read('/ready')
const m=JSON.parse(await read('/metrics'))
const alerts=[]
if(m.rss>maxRssMiB*1048576)alerts.push('gateway memory budget')
if(m.oldestMs>1000||m.oldestPageMs>30000)alerts.push('stalled delivery')
if(m.noticeOverflow)alerts.push("missed notifications since start")
if(m.storageErrors)alerts.push('storage errors since start')
if(m.backend==='sqlite'&&(!m.writable||!m.freeBytes||m.walBytes===null||m.walBytes>268435456))alerts.push('disk or WAL pressure')
if(requireDrill&&(!Number.isFinite(m.restoreDrillAgeSeconds)||m.restoreDrillAgeSeconds>maxBackupAgeSeconds))alerts.push('restore evidence stale')
console.log(JSON.stringify({ok:!alerts.length,alerts,metrics:m}))
if(alerts.length)process.exitCode=1
