import {createServer} from 'node:http'
import pg from 'pg'
import {mustGetMutator,mustGetQuery} from '@rocicorp/zero'
import {handleMutateRequest,handleQueryRequest} from '@rocicorp/zero/server'
import {zeroNodePg} from '@rocicorp/zero/server/adapters/pg'
import {mutators,queries,schema} from './schema.mjs'
const db=zeroNodePg(schema,new pg.Pool({connectionString:process.env.ZERO_UPSTREAM_DB}))
createServer(async(q,r)=>{try{
  const chunks=[];for await(const d of q)chunks.push(d)
  const userID=q.headers.authorization?.slice(7)??null
  const request=new Request('http://127.0.0.1'+q.url,{method:'POST',headers:q.headers,body:Buffer.concat(chunks)})
  const result=q.url.startsWith('/query')
    ?await handleQueryRequest({handler:(name,args)=>mustGetQuery(queries,name).fn({args}),schema,request,userID})
    :await handleMutateRequest({dbProvider:db,handler:transact=>transact((tx,name,args)=>mustGetMutator(mutators,name).fn({args,tx})),request,userID})
  r.setHeader('content-type','application/json');r.end(JSON.stringify(result))
}catch(e){console.error(e);r.statusCode=500;r.end(e.message)}}).listen(3000)
