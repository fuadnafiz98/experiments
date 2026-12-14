#!/usr/bin/env node
import {parseArgs} from 'node:util'
import {discover,localURL,prepare} from './lib/routes.mjs'
import {launch,attach} from './lib/viewer.mjs'
import {once} from 'node:events'
const {values:flags,positionals}=parseArgs({allowPositionals:true,options:{
 help:{type:'boolean'},list:{type:'boolean'},project:{type:'string'},'base-path':{type:'string'},
 warm:{type:'string',multiple:true},'warm-static':{type:'boolean'},'prepare-only':{type:'boolean'},
 count:{type:'string',default:'100'},zoom:{type:'string',default:'60%'},mode:{type:'string',default:'eco'}
}})
if(flags.help||(!flags.list&&!positionals.length)){
 console.log(`everyscreen http://localhost:3000/start [--mode eco|all|visible] [--count 50|100] [--zoom 60%]
  --list --project DIR      List App and Pages Router patterns (no requests)
  --warm /path              Prepare a safe local GET before opening (repeatable)
  --warm-static --project DIR  GET all discovered static pages, only for trusted read-only routes
  --base-path /prefix       Prefix discovered routes
  --prepare-only            Prepare then exit without launching Chromium`)
 process.exit(0)
}
if((flags.list||flags['warm-static'])&&!flags.project)throw Error('Supply --project DIR')
if(!['eco','all','visible'].includes(flags.mode)||!['50','100'].includes(flags.count)||!['25%','40%','60%','100%'].includes(flags.zoom))throw Error('Invalid viewer setting. See --help')
const paths=flags.project?discover(flags.project,flags['base-path']):[]
if(flags.list){console.log(paths.join('\n'));process.exit(0)}
const target=localURL(positionals[0])
const warm=flags.warm||[]
if(flags['warm-static'])warm.push(...paths.filter(p=>!p.includes('[')))
const extra=flags['prepare-only']?warm:warm.filter(p=>p!==target.pathname+target.search)
const warming=extra.length?prepare(target.origin,extra):null
if(warming&&!flags['prepare-only'])warming.then(result=>{
 console.log('Prepared',result.routes.length,'additional routes')
 if(result.errors.length)console.warn('Skipped:',result.errors)
}).catch(error=>{console.error(error.message);process.exitCode=1})
if(flags['prepare-only']&&warming){
 const result=await warming
 console.log('Prepared',result.routes.length,'routes')
 if(result.errors.length){
   console.warn('Skipped:',result.errors)
   process.exitCode=1
 }
}
if(!flags['prepare-only']){
 // Start the app while other routes compile. Avoid requesting the first page twice.
 const browser=await launch(false)
 try{
   const page=await browser.newPage({viewport:null})
   await attach(page,target.href,flags)
   if(!page.isClosed())await once(page,'close')
 }finally{await browser.close()}
}
