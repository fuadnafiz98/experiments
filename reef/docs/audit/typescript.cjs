const {Turbopuffer,decodeVector,encodeVector} = require('@turbopuffer/turbopuffer');
const api=new Turbopuffer({baseURL:"http://127.0.0.1:8900",apiKey:process.env.REEF_API_KEY,maxRetries:0});
const ns=api.namespace("ts");
const results={};
async function call(id,method,args,client=ns){
 try {
   const r=await client[method](...args);
   results[id]={method,args,response:r};
   return r
 } catch(e){results[id]={method,args,status:e.status,error:e.error};}
}
async function run(){
 await call("K66","write",[{upsert_rows:[{id:2,vector:new Float32Array([0,1]),tag:"z"},{id:1,vector:[1,0],tag:"a"}],distance_metric:"cosine_distance"}]);
 await call("K66.columns","write",[{upsert_columns:{id:[3],vector:[new Float32Array([1,1])],tag:["b"]}}]);
 await call("K66.patch","write",[{patch_rows:[{id:3,tag:"y"}],patch_condition:["tag","Eq","b"],return_affected_ids:true}]);
 const q={order_by:["id","asc"],limit:3,include_attributes:["tag"]};
 await call("K67","query",[q]);
 await call("K67.group","query",[{aggregate_by:{n:["Count"]},group_by:["tag"],limit:3}]);
 await call("K67.vec","query",[{rank_by:["vector","ANN",[1,0]],limit:3,vector_encoding:"base64",include_attributes:["vector"]}]);
 await call("K68","multiQuery",[{queries:[q,{rank_by:["vector","ANN",[0,1]],limit:3}]}]);
 await call("K68.rrf","multiQuery",[{queries:[{rank_by:["vector","ANN",[1,0]],limit:3},{rank_by:["vector","ANN",[0,1]],limit:3}],rerank_by:["RRF",{weights:[1,2],rank_constant:20}],limit:{total:2},offset:1}]);
 await call("K69","explainQuery",[q]);
 await call("K70","recall",[{num:1,top_k:2,include_ground_truth:true}]);
 await call("K71","schema",[]);
 await call("K72","updateSchema",[{schema:{z:"uint"}}]);
 await call("K73","metadata",[]);
 await call("K74","updateMetadata",[{read_only:false,pinning:null}]);
 await call("K75","hintCacheWarm",[]);
 await call("K76","copyFrom",[{source_namespace:"ts"}],api.namespace("ts-copy"));
 await call("K77","branchFrom",[{source_namespace:"ts"}],api.namespace("ts-branch"));
 const dest=api.namespace("ts-start");
 const op=await call("K78","startCopyFrom",[{source_namespace:"ts"}],dest);
 if(op?.token)for(let i=0;i<50;i++){
   const answer=await call("K79","pollCopyFrom",[op.token],dest);
   if(answer?.status!=="running")break;
   await new Promise(resolve=>setTimeout(resolve,30));
 }
 if(results.K79)results.K79.args=["{token}"];
 await call("K65.yes","exists",[]);
 const names=[];
 for await(const n of api.namespaces({prefix:"ts",page_size:2}))names.push(n.id);
 results.K65={names};
 await call("K80","deleteAll",[]);
 await call("K80.404","deleteAll",[]);
 await call("K65.no","exists",[]);
 results.helpers={encoded:encodeVector([1,0]),decoded:Array.from(decodeVector(encodeVector([1,0]),"f32"))};
 console.log(JSON.stringify(results,(k,v)=>/token|cursor|operation_id|authorization|api_key/i.test(k)?"{redacted}":v,2));
}
run()
