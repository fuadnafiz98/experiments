import * as Y from 'yjs'
import {strict as assert} from 'node:assert'
import {random} from './random.mjs'
import {validNote} from '../document.mjs'
import {createHash} from 'node:crypto'
const first=Number(process.argv[2]??1),runs=Number(process.argv[3]??100)
const stats={first,runs,edits:0,partials:0,duplicates:0,restores:0,merges:0}
const digest=createHash('sha256')
const tokens=['é','🌅','月','α','a','\n','🌲','é','🎨']
for(let seed=first;seed<first+runs;seed++){
  const docs=[]
  try{
    const pick=random(seed)
    function make(id){
      const doc=new Y.Doc()
      doc.clientID=id
      doc.getText('note')
      docs.push(doc)
      return doc
    }
    const original=make(1)
    original.getText('note').insert(0,'The sun rises over the lake.')
    const updates=[Y.encodeStateAsUpdate(original)]
    const actors=Array.from({length:6},(_,i)=>make(i+2))
    for(const doc of actors)Y.applyUpdate(doc,updates[0])
    // Independent edits at the same offset followed by two isolated groups.
    for(let i=0;i<96;i++){
      const actor=i<6?i:pick(6)
      const doc=actors[actor],txt=doc.getText('note')
      const chars=Array.from(txt.toString())
      const offset=i<6?4:pick(chars.length+1),n=pick(4)
      const left=chars.slice(0,offset).join('').length
      const length=chars.slice(offset,offset+n).join('').length
      let update
      doc.once('update',data=>{update=data})
      doc.transact(()=>{
        if(i>=6&&length)txt.delete(left,length)
        if(i<6||!length||pick(4))txt.insert(left,tokens[pick(tokens.length)])
      })
      assert.ok(validNote(update),'journal validator rejected local edit')
      updates.push(update)
      stats.edits++
      if(i>=6&&pick(2)){
        const peer=actors[3*Math.floor(actor/3)+pick(3)]
        const delta=Y.encodeStateAsUpdate(doc,Y.encodeStateVector(peer))
        Y.applyUpdate(peer,delta)
        stats.partials++
      }
    }
    const canonical=make(10)
    for(const u of updates)Y.applyUpdate(canonical,u)
    const expected=canonical.getText('note').toString()
    const vector=doc=>[...Y.decodeStateVector(Y.encodeStateVector(doc))].sort(([a],[b])=>a-b)
    const expectedVector=vector(canonical)
    const check=doc=>{
      assert.equal(doc.getText('note').toString(),expected)
      assert.deepEqual(vector(doc),expectedVector)
      assert.equal(doc.store.pendingStructs,null)
      assert.equal(doc.store.pendingDs,null)
    }
    for(const actor of actors){
      const queue=updates.slice()
      while(queue.length){
        const [u]=queue.splice(pick(queue.length),1)
        Y.applyUpdate(actor,u)
        if(pick(4)===0){Y.applyUpdate(actor,u);stats.duplicates++}
      }
      check(actor)
      const restored=make(20+stats.restores++)
      Y.applyUpdate(restored,Y.encodeStateAsUpdate(actor))
      check(restored)
    }
    const merged=make(11)
    Y.applyUpdate(merged,Y.mergeUpdates(updates.reverse()))
    check(merged)
    stats.merges++
    digest.update(JSON.stringify([seed,expected,expectedVector]))
  }catch(e){console.error('Replay with node lab/documents.mjs '+seed+' 1');throw e}
  finally{for(const d of docs)d.destroy()}
}
console.log(JSON.stringify({...stats,digest:digest.digest('hex')}))
