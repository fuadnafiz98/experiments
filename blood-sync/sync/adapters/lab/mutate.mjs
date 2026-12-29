import {mkdtempSync,mkdirSync,copyFileSync,rmSync,readFileSync,writeFileSync} from 'node:fs'
import {fileURLToPath} from 'node:url'
import {join} from 'node:path'
import {spawnSync} from 'node:child_process'
import assert from 'node:assert/strict'

// Fixed, auditable first-order mutants. The originals are never edited.
const sources=['service/client.mjs','service/gateway.mjs','rooms.mjs','motion.mjs']
const changes=[
  [0,'accept zero receipt',"||ack.seq==='0'",''],
  [0,'accept another request','ack.id!==row.id||',''],
  [0,'ignore receipt sequence','!sequence(ack.seq)||',''],
  [0,'ignore receipt kind',"ack.op!=='ack'||",''],
  [0,'allow foreign binding','this.binding!==session.binding','false'],
  [0,'accept noncanonical cursor','!sequence(page.next)||',''],
  [0,'accept noncanonical head','!sequence(page.head)||',''],
  [0,'accept gaps','page.after!==this.cursor()||',''],
  [0,'omit span check','BigInt(page.next)!==BigInt(page.after)+BigInt(page.deltas.length)||',''],
  [0,'allow page past head','BigInt(page.next)>BigInt(page.head)||',''],
  [0,'accept stalled page','page.head!==page.next','false'],
  [0,'commit partial page',"exec('ROLLBACK')","exec('COMMIT')"],
  [0,'skip cursor advancement','run(page.next)','run(page.after)'],
  [0,'reverse outbox order','ORDER BY rowid LIMIT','ORDER BY rowid DESC LIMIT','sim'],
  [0,'delete other queued edits','DELETE FROM pending WHERE id=?','DELETE FROM pending WHERE id=? OR 1','sim'],
  [0,'skip pagination','BigInt(this.cursor())<head','false','sim'],
  [0,'reverse replay order','FROM log ORDER BY seq','FROM log ORDER BY seq DESC','sim'],
  [1,'accept noncanonical base64',"||b.toString('base64')!==s",''],
  [1,'allow empty body','!b.length||',''],
  [1,'skip decoded size cap','b.length>max||',''],
  [2,'skip payload size cap','&&update.length<=1048576',''],
  [2,'allow unknown compression flags','&&frame[0]<=1',''],
  [2,'invert replay bit','replayed:!!b[i*9+8]','replayed:!b[i*9+8]','sim'],
  [3,'omit lowest coordinate','n>=-32768','n>-32768'],
  [3,'allow coercion','Number.isInteger(n)&&n>=-32768','n>=-32768'],
  [3,'exclude boundary neighbors','d<=radius**2','d<radius**2'],
  [3,'reverse tie break','a.id-b.id','b.id-a.id'],
  [3,'ignore visibility limit','.slice(0,limit)','.slice(0,255)'],
  [3,'accept trailing bytes','i===frame.length','i<=frame.length'],
  [3,'allow duplicate ticks','tick<=this.tick','tick<this.tick'],
  [3,'reverse x delta','old.x+v.getInt8(i)','old.x-v.getInt8(i)'],
  [3,'keep departed players','const players=new Map()','const players=new Map(this.players)']
]
const root=fileURLToPath(new URL('../',import.meta.url))
const tmp=mkdtempSync(join(root,'.mutants-'))
const results=[]
function run(suite){
  const cmd=suite==='sim'?['lab/simulate.mjs','1','2']:['lab/fuzz.mjs','79','350']
  const result=spawnSync(process.execPath,cmd,{cwd:tmp,encoding:'utf8',timeout:20000})
  if(result.error||result.signal||/SyntaxError|ERR_MODULE_NOT_FOUND/.test(result.stderr))throw Error(result.stderr||String(result.error??result.signal))
  return result
}
try{
  for(const path of ['build','lab','service'])mkdirSync(join(tmp,path))
  for(const path of [...sources,'lab/simulate.mjs','lab/random.mjs','lab/fuzz.mjs','service/admission.mjs','build/worker'])
    copyFileSync(join(root,path),join(tmp,path))
  for(const suite of ['fuzz','sim']){
    const control=run(suite)
    assert.equal(control.status,0,control.stderr)
  }
  for(const [index,name,from,to,suite='fuzz'] of changes){
    const file=sources[index],original=readFileSync(join(root,file),'utf8')
    assert.ok(original.includes(from)&&from!==to,name)
    writeFileSync(join(tmp,file),original.replace(from,to))
    const result=run(suite)
    writeFileSync(join(tmp,file),original)
    const killed=result.status!==0
    results.push({file,name,suite,killed,diagnostic:killed?result.stderr.split('\n').find(l=>/AssertionError|^Error:|^RangeError:/.test(l)):undefined})
  }
  const survivors=results.filter(m=>!m.killed).map(m=>m.name)
  console.log(JSON.stringify({total:results.length,killed:results.length-survivors.length,survivors,results},null,2))
  if(survivors.length)process.exitCode=1
}finally{rmSync(tmp,{recursive:true,force:true})}
