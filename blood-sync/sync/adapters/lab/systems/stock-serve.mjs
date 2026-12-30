import {once} from 'node:events'
import {fixture,credential} from '../../service/fixture.mjs'

const [rooms,per]=process.env.CROWD.split('x').map(Number)
const people=Array.from({length:rooms*per},(_,i)=>credential('u'+i,['r'+Math.floor(i/per)]))
const f=await fixture(people,{early:process.env.EARLY==='1'||null,shards:Number(process.env.SHARDS??1)})
process.stdout.write(JSON.stringify({port:Number(new URL(f.url).port),certificate:f.ca.toString(),tokens:people.map(p=>p.token).join('')})+'\n')
process.stdin.resume();await once(process.stdin,'end');await f.close();process.exit(0)
