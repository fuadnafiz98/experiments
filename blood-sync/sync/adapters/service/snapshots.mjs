import {createHash} from 'node:crypto'
import {mkdir,readFile,rename,writeFile} from 'node:fs/promises'
import {join} from 'node:path'

const identifier=/^[A-Za-z0-9_-]{1,64}$/
const decoder=new TextDecoder('utf-8',{fatal:true})
// Keeps the reduced state of long rooms so that people joining skip the history.
// It applies saved edits exactly as the clients do, including which ones to skip.
export function snapshots({store,dir,reducer,behind=256,every=5000,rooms=64,limit=131072}){
  const entries=new Map(),counters={snapshotReads:0,snapshotEdits:0,snapshotFiles:0,snapshotErrors:0}
  const place=(topic,schema)=>join(dir,createHash('sha256').update(topic+'/'+schema).digest('hex')+'.json')
  async function load(topic,rules,generation){
    try{
      const {g,schema,seq,state}=JSON.parse(await readFile(place(topic,rules.schema)))
      if(g===generation&&schema===rules.schema&&/^\d{1,19}$/.test(seq))return {seq:BigInt(seq),state}
    }catch(e){if(e.code!=='ENOENT')counters.snapshotErrors++}
    return {seq:0n,state:rules.initial}
  }
  async function keep(topic,rules,generation,{seq,text}){
    const path=place(topic,rules.schema)
    await mkdir(dir,{recursive:true,mode:0o700})
    await writeFile(path+'.next',`{"g":${JSON.stringify(generation)},"schema":${JSON.stringify(rules.schema)},"seq":"${seq}","state":${text}}`,{mode:0o600})
    await rename(path+'.next',path)
    counters.snapshotFiles++
  }
  async function build(topic,rules,generation,head,entry){
    if(entry.seq===undefined)Object.assign(entry,await load(topic,rules,generation),{text:null})
    if(entry.seq>head)Object.assign(entry,{seq:0n,state:rules.initial,text:null})
    entry.kept??=entry.seq
    while(entry.seq<head){
      const {deltas,next}=await store.pull(topic,entry.seq)
      if(!deltas.length)break
      for(const delta of deltas){
        let packet
        try{packet=JSON.parse(decoder.decode(delta))}catch{continue}
        if(!packet||typeof packet!=='object'||typeof packet.id!=='string'||!identifier.test(packet.id)||!('action' in packet))continue
        try{entry.state=rules.reduce(entry.state,packet.action,packet.id)}catch{}
      }
      counters.snapshotEdits+=deltas.length
      entry.seq=next;entry.text=null
    }
    entry.text??=JSON.stringify(entry.state)
    if(entry.seq-entry.kept>=BigInt(every)&&!entry.keeping){
      entry.keeping=true
      const copy={seq:entry.seq,text:entry.text}
      keep(topic,rules,generation,copy).then(()=>{entry.kept=copy.seq},()=>{counters.snapshotErrors++}).finally(()=>{entry.keeping=false})
    }
  }
  return {
    counters,behind:BigInt(behind),
    schema:topic=>reducer(topic)?.schema,
    async read(topic,schema,generation,head){
      const rules=reducer(topic)
      if(!rules||rules.schema!==schema)return
      const key=topic+'/'+schema
      let entry=entries.get(key)
      if(entry)entries.delete(key)
      else entry={}
      entries.set(key,entry)
      if(entries.size>rooms)entries.delete(entries.keys().next().value)
      if(entry.seq===undefined||entry.seq+BigInt(behind)/2n<head||entry.seq>head){
        entry.work??=build(topic,rules,generation,head,entry).finally(()=>{entry.work=undefined})
        await entry.work
      }
      if(entry.text===null||entry.text.length>limit)return
      counters.snapshotReads++
      return {seq:entry.seq,text:entry.text}
    },
  }
}
