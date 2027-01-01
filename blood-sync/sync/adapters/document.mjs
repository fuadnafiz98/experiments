import * as Y from 'yjs'

// Pixelroom accepts plain Y.Text insertions and deletes only.
export function validNote(bytes) {
  try {
    const {structs,ds}=Y.decodeUpdate(bytes)
    if(!structs.length&&!ds.clients.size)return false
    if(structs.length>256||ds.clients.size>256)return false
    return structs.every(s=>s instanceof Y.Item && s.content instanceof Y.ContentString &&
      (s.parent==null||s.parent==='note') && !s.parentSub && s.id.client!==1 && s.length>0)
  } catch { return false }
}

// What every note starts with. The server and every browser must make the very same first edit.
export const noteSeed='Meet at the trailhead at 7 am. Follow the river through the pines until the path opens onto the lake.\n\nWhat to bring\n•  A sketchbook and a soft pencil\n•  A picnic for the dock\n•  A warm layer for sunset\n\nField observations\n'
export function noteStart(){
  const doc=new Y.Doc()
  doc.clientID=1
  doc.getText('note').insert(0,noteSeed)
  return doc
}
// The server keeps each open note as a document, so joining costs one state and not the history.
// Deleted text is dropped from it, which Yjs allows: the places of the letters stay known.
export const noteRules={
  schema:'note-1',
  begin:noteStart,
  reduce(doc,action){
    if(typeof action?.update!=='string')throw Error('update')
    Y.applyUpdate(doc,Buffer.from(action.update,'base64'))
    return doc
  },
  pack:doc=>Buffer.from(Y.encodeStateAsUpdate(doc)).toString('base64'),
  unpack(text){
    const doc=new Y.Doc()
    Y.applyUpdate(doc,Buffer.from(text,'base64'))
    return doc
  },
}
