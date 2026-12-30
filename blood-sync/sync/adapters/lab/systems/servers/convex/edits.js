import {mutationGeneric as mutation,queryGeneric as query} from 'convex/server'
import {v} from 'convex/values'
export const latest=query({args:{room:v.string()},handler:(ctx,{room})=>ctx.db.query('edits').withIndex('by_room',q=>q.eq('room',room)).order('desc').take(50)})
export const add=mutation({args:{id:v.string(),room:v.string(),text:v.string()},handler:async(ctx,row)=>{await ctx.db.insert('edits',row)}})
