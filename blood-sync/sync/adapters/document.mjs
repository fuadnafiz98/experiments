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
