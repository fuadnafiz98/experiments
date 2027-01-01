import {createHash} from 'node:crypto'
import {mkdir,readFile,rename,writeFile} from 'node:fs/promises'
import {join} from 'node:path'
import {promisify} from 'node:util'
import {brotliCompress,constants,gzip} from 'node:zlib'

const identifier=/^[A-Za-z0-9_-]{1,64}$/
const decoder=new TextDecoder('utf-8',{fatal:true})
const pressers={br:promisify(brotliCompress),gzip:promisify(gzip)}
// Keeps the reduced state of long rooms so that people joining skip the history.
// It applies saved edits exactly as the clients do, including which ones to skip.
// Rules may bring begin() for a state of their own, which reduce() may then change
// in place, and pack() and unpack() to turn that state into plain JSON and back.
// A state may leave old pieces behind: reduce() gets put(name,value) as its fourth
// argument and parted(state,name) tells whether a piece was put. A piece is the same
// for everybody, for ever, so it is saved once and served on request.
// An inline reply must fit the gateway's 196608 bytes, so limit counts bytes. state()
// has no such limit. memory bounds the packed states kept between requests.
export function snapshots({store,dir,reducer,behind=256,every=5000,rooms=64,limit=131072,memory=33554432}){
  const entries=new Map(),counters={snapshotReads:0,snapshotEdits:0,snapshotFiles:0,snapshotErrors:0,snapshotParts:0,snapshotBytes:0}
  const base=(topic,schema)=>join(dir,createHash('sha256').update(topic+'/'+schema).digest('hex'))
  const fresh=rules=>({seq:0n,state:rules.begin?rules.begin():rules.initial})
  async function load(topic,rules,generation){
    try{
      const {g,schema,seq,state}=JSON.parse(await readFile(base(topic,rules.schema)+'.json'))
      if(g===generation&&schema===rules.schema&&/^\d{1,19}$/.test(seq))return {seq:BigInt(seq),state:rules.unpack?rules.unpack(state):state}
    }catch(e){if(e.code!=='ENOENT')counters.snapshotErrors++}
    return fresh(rules)
  }
  async function replace(path,text){
    await writeFile(path+'.next',text,{mode:0o600})
    await rename(path+'.next',path)
    counters.snapshotFiles++
  }
  async function keep(topic,rules,generation,entry,{seq,text}){
    // The state says which pieces exist, so they are saved before it.
    await entry.writes
    if(entry.lost)throw Error('piece not saved')
    await mkdir(dir,{recursive:true,mode:0o700})
    await replace(base(topic,rules.schema)+'.json',`{"g":${JSON.stringify(generation)},"schema":${JSON.stringify(rules.schema)},"seq":"${seq}","state":${text}}`)
  }
  const pieces=(topic,rules,generation)=>join(base(topic,rules.schema)+'.parts',generation)
  async function build(topic,rules,generation,head,entry){
    if(entry.seq===undefined){
      const known=await load(topic,rules,generation)
      Object.assign(entry,head!==undefined&&known.seq>head?fresh(rules):known,{text:null})
    }
    entry.kept??=entry.seq
    const folder=pieces(topic,rules,generation)
    const put=(name,value)=>{
      if(typeof name!=='string'||!identifier.test(name))throw Error('piece name')
      const text=JSON.stringify(value)
      counters.snapshotParts++
      entry.writes=(entry.writes??mkdir(folder,{recursive:true,mode:0o700})).then(()=>replace(join(folder,name+'.json'),text))
        .catch(()=>{counters.snapshotErrors++;entry.lost=true})
    }
    while(head===undefined||entry.seq<head){
      const {deltas,next}=await store.pull(topic,entry.seq).catch(error=>{
        // A saved state from after the end of this history belongs to another one.
        if(error.message!=='cursor ahead'||entry.seq===0n)throw error
        Object.assign(entry,fresh(rules),{text:null,kept:0n})
        return store.pull(topic,0n)
      })
      if(!deltas.length)break
      for(const delta of deltas){
        let packet
        try{packet=JSON.parse(decoder.decode(delta))}catch{continue}
        if(!packet||typeof packet!=='object'||typeof packet.id!=='string'||!identifier.test(packet.id)||!('action' in packet))continue
        try{entry.state=rules.reduce(entry.state,packet.action,packet.id,put)}catch{}
      }
      counters.snapshotEdits+=deltas.length
      entry.seq=next;entry.text=null
      // Do not read the history faster than its pieces can be saved.
      await entry.writes
    }
    if(entry.text===null){
      entry.text=JSON.stringify(rules.pack?rules.pack(entry.state):entry.state)
      entry.size=Buffer.byteLength(entry.text)
      entry.packed=new Map()
      entry.at=Date.now()
    }
    if(entry.seq-entry.kept>=BigInt(every)&&!entry.keeping){
      entry.keeping=true
      const copy={seq:entry.seq,text:entry.text}
      keep(topic,rules,generation,entry,copy).then(()=>{entry.kept=copy.seq},()=>{counters.snapshotErrors++}).finally(()=>{entry.keeping=false})
    }
  }
  function held(){
    let bytes=0
    for(const entry of entries.values())bytes+=entry.size??0
    return counters.snapshotBytes=bytes
  }
  // The newest state of a room, at least as far as head. Without a head, to the end of the history.
  async function current(topic,rules,generation,head){
    const key=topic+'/'+rules.schema
    let entry=entries.get(key)
    if(entry)entries.delete(key)
    else entry={}
    entries.set(key,entry)
    // A reader that looked up the head earlier than others may find the entry already past it.
    if(entry.work||entry.seq===undefined||head===undefined||entry.seq+BigInt(behind)/2n<head){
      entry.work??=build(topic,rules,generation,head,entry).finally(()=>{entry.work=undefined})
      await entry.work
    }
    for(const old of entries.keys()){
      if(entries.size<=rooms&&held()<=memory)break
      if(old!==key&&!entries.get(old).work)entries.delete(old)
    }
    return entry
  }
  return {
    counters,behind:BigInt(behind),
    schema:topic=>reducer(topic)?.schema,
    async read(topic,schema,generation,head){
      const rules=reducer(topic)
      if(!rules||rules.schema!==schema)return
      const entry=await current(topic,rules,generation,head)
      if(entry.text===null||entry.size>limit)return
      counters.snapshotReads++
      return {seq:entry.seq,text:entry.text}
    },
    // The whole state as one JSON document {g,seq,state}, compressed once for everybody who asks at this point.
    // It is packed again at most four times a second, or when it is too far behind the head the reader saw,
    // but never twice within a tenth of a second, so asking often costs little. The reader pulls the few edits after it as usual.
    async state(topic,schema,generation,encoding,least){
      const rules=reducer(topic)
      if(!rules||rules.schema!==schema)return
      let entry=entries.get(topic+'/'+schema)
      const recent=entry?.text!=null&&!entry.work&&(Date.now()-entry.at<(least===undefined?250:100)||least!==undefined&&entry.seq+BigInt(behind)/2n>=least)
      if(!recent)entry=await current(topic,rules,generation)
      if(entry.text===null)return
      counters.snapshotReads++
      const {seq,packed}=entry
      if(!packed.has(''))packed.set('',Buffer.from(`{"g":${JSON.stringify(generation)},"seq":"${seq}","state":${entry.text}}`))
      if(!pressers[encoding])return {seq,body:packed.get('')}
      if(!packed.has(encoding))packed.set(encoding,pressers[encoding](packed.get(''),encoding==='br'
        ?{params:{[constants.BROTLI_PARAM_QUALITY]:5,[constants.BROTLI_PARAM_SIZE_HINT]:packed.get('').length}}:{level:6}))
      return {seq,encoding,body:await packed.get(encoding)}
    },
    // One piece that a state left behind, as JSON text. It never changes.
    async part(topic,schema,generation,name,encoding){
      const body=await this.piece(topic,schema,generation,name)
      if(!body||!pressers[encoding])return body&&{body}
      return {encoding,body:await pressers[encoding](body,encoding==='br'?{params:{[constants.BROTLI_PARAM_QUALITY]:5}}:{level:6})}
    },
    async piece(topic,schema,generation,name){
      const rules=reducer(topic)
      if(!rules?.parted||rules.schema!==schema||typeof name!=='string'||!identifier.test(name))return
      let entry=entries.get(topic+'/'+schema)
      if(entry?.seq===undefined||entry.work||!rules.parted(entry.state,name))entry=await current(topic,rules,generation)
      if(!rules.parted(entry.state,name))return
      const path=join(pieces(topic,rules,generation),name+'.json')
      for(;;){
        await entry.writes
        try{
          const body=await readFile(path)
          // A power cut can leave an empty or unfinished file.
          JSON.parse(body)
          return body
        }catch(e){
          if(e.code!=='ENOENT'&&!(e instanceof SyntaxError)||entry.again){counters.snapshotErrors++;return}
        }
        // The files were lost. The history still has everything, so make them again, once.
        entry.again=true
        entry.work??=(async()=>{
          Object.assign(entry,fresh(rules),{text:null,lost:false})
          await build(topic,rules,generation,undefined,entry)
        })().finally(()=>{entry.work=undefined})
        await entry.work
      }
    },
  }
}
