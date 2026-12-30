import {defineSchema,defineTable} from 'convex/server'
import {v} from 'convex/values'
export default defineSchema({edits:defineTable({id:v.string(),room:v.string(),text:v.string()}).index('by_room',['room'])})
