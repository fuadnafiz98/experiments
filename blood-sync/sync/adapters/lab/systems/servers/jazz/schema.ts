import {schema as s} from 'jazz-tools'
export const schema=s.defineSchema({edits:s.table({key:s.string(),room:s.string(),text:s.string()})})
export const permissions=schema.definePermissions({edits:{read:true,insert:true}})
