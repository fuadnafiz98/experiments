import {createBuilder,createSchema,defineMutator,defineMutators,defineQueries,defineQuery,string,table} from '@rocicorp/zero'
export const schema=createSchema({tables:[table('edits').columns({id:string(),room:string(),text:string()}).primaryKey('id')]})
const zql=createBuilder(schema)
export const queries=defineQueries({room:defineQuery(({args})=>zql.edits.where('room',args))})
export const mutators=defineMutators({edit:defineMutator(async({tx,args})=>{await tx.mutate.edits.insert(args)})})
