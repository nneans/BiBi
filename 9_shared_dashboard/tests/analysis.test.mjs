import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {runInNewContext} from 'node:vm';
import {gzipSync} from 'node:zlib';
import worker from '../worker/handler.mjs';
import {issueSession} from '../worker/password.mjs';
const origin='https://dashboard.example',env={SUPABASE_URL:'https://test.supabase.co',SUPABASE_PUBLISHABLE_KEY:'key',BIBI_API_TOKEN:'a'.repeat(64),BIBI_PASSWORD_VERIFIER:'a'.repeat(32)+':'+'b'.repeat(64),BIBI_SESSION_SECRET:'session-secret-'.repeat(4),BIBI_WORKER_TOKEN:'worker-secret-'.repeat(6)};
const session=await issueSession(env),id='11111111-2222-4333-8444-555555555555';
const post=(route,body={},headers={})=>new Request(origin+'/api/analysis/worker/'+route,{method:'POST',headers:{'content-type':'application/json',...headers},body:JSON.stringify(body)});
test('password visitors cannot claim worker jobs or forge platform identity',async()=>{
  for(const h of [{Cookie:'bibi_session='+session},{'oai-authenticated-user-id':'owner'},{}])assert.equal((await worker.fetch(post('claim',{worker:'PC'},h),env,{})).status,401);
});
test('a worker needs its separate bearer and no browser password session',async()=>{
  const native=globalThis.fetch;let sent;
  globalThis.fetch=async(url,opts)=>{sent={url,body:JSON.parse(opts.body)};return Response.json({run_id:id,revision:1,review_count:10})};
  try{const r=await worker.fetch(post('claim',{worker:'PC'},{Authorization:'Bearer '+env.BIBI_WORKER_TOKEN}),env,{});assert.equal(r.status,200);assert.ok(sent.url.endsWith('/bibi_ai_claim'));assert.equal(sent.body.p_token,env.BIBI_API_TOKEN);assert.equal(sent.body.p_worker,'PC');}finally{globalThis.fetch=native}
});
test('future PC is not implicitly enrolled when worker secret is absent',async()=>{
  assert.equal((await worker.fetch(post('claim'),{...env,BIBI_WORKER_TOKEN:undefined},{})).status,503);
});
test('viewer status is protected, and a browser can never publish',async()=>{
  assert.equal((await worker.fetch(new Request(origin+'/api/analysis/status'),env,{})).status,401);
  const native=globalThis.fetch;globalThis.fetch=async()=>Response.json({enabled:false,state:'disconnected',pending:12});
  try{const r=await worker.fetch(new Request(origin+'/api/analysis/status',{headers:{Cookie:'bibi_session='+session}}),env,{});assert.equal(r.status,200);assert.equal((await r.json()).state,'disconnected');}finally{globalThis.fetch=native}
});
test('invalid paths, chunks, provenance and run IDs cannot reach the database',async()=>{
  const native=globalThis.fetch;let called=0;globalThis.fetch=async()=>{called++;throw Error('unexpected')};
  const auth={Authorization:'Bearer '+env.BIBI_WORKER_TOKEN};
  try{
    for(const [route,body]of [['asset',{run_id:id,path:'/index.html',index:0,total:1,sha256:'a'.repeat(64),body:'abcd'}],['rows',{run_id:'bad'}],['publish',{run_id:id,manifest:[],meta:{}}],['heartbeat',{run_id:id,phase:'analyse',done:10,total:1}]]){
      assert.equal((await worker.fetch(post(route,body,auth),env,{})).status,400);
    }assert.equal(called,0);
  }finally{globalThis.fetch=native}
});
const provenance={until:'2026-11-17',checkpoint_id:'484fc725cf460e91da44f1f27da23de699293da05a21f64d822d49e6c4830d96',source_commit:'ea4bcfa6a872213e9fefb3a16fd2d19244a22f02',products:1,review_count:10};
const manifest=['/mdl.json','/asp.json'].map(path=>({path,total:1,sha256:'a'.repeat(64)})),auth={Authorization:'Bearer '+env.BIBI_WORKER_TOKEN};
test('truncated gzip never gets validated for publication',async()=>{
  const native=globalThis.fetch,calls=[];
  globalThis.fetch=async(url)=>{calls.push(url);return Response.json(url.endsWith('staged_get')?{body:Buffer.from([31,139,0,0]).toString('base64')}:{ok:true})};
  try{const r=await worker.fetch(post('asset',{run_id:id,path:'/mdl.json',index:0,total:1,sha256:'a'.repeat(64),body:'H4sAAA=='},auth),env,{});assert.equal(r.status,400);assert.ok(!calls.some(x=>x.endsWith('validate_asset')));}finally{globalThis.fetch=native}
});
test('a model snapshot cannot omit its map, keyword and flow shards',async()=>{
  const native=globalThis.fetch;let published=false;
  globalThis.fetch=async(url,opts)=>{
    if(url.endsWith('run_status'))return Response.json({complete:false});
    if(url.endsWith('staged_get')){const p=JSON.parse(opts.body).p_path;return Response.json({body:gzipSync(JSON.stringify(p==='/mdl.json'?{until:provenance.until,p:{p:{}}}:{p:{p:{}},order:['p'],shard:{p:0},aspects:Array(13).fill([])})).toString('base64')})}
    published=true;return Response.json({});
  };
  try{const r=await worker.fetch(post('publish',{run_id:id,manifest,meta:provenance},auth),env,{});assert.equal(r.status,400);assert.equal(published,false);}finally{globalThis.fetch=native}
});
test('retry after committed publication succeeds without staging files',async()=>{
  const native=globalThis.fetch;globalThis.fetch=async url=>{assert.ok(url.endsWith('run_status'));return Response.json({complete:true,live_run:id})};
  try{const r=await worker.fetch(post('publish',{run_id:id,manifest,meta:provenance},auth),env,{});assert.equal(r.status,200);assert.equal((await r.json()).published,true);}finally{globalThis.fetch=native}
});
test('Claude pause requires a worker bearer and forwards only the authorized run ID',async()=>{
  const native=globalThis.fetch,calls=[];
  globalThis.fetch=async(url,opts)=>{calls.push([url,JSON.parse(opts.body)]);return Response.json({ok:true,revision:7});};
  try{
    assert.equal((await worker.fetch(post('pause',{run_id:id},{Cookie:'bibi_session='+session}),env,{})).status,401);
    assert.equal((await worker.fetch(post('pause',{run_id:id,reason:'private detail'},auth),env,{})).status,400);
    const paused=await worker.fetch(post('pause',{run_id:id},auth),env,{});
    assert.deepEqual(await paused.json(),{ok:true,revision:7});
    assert.deepEqual(calls,[[env.SUPABASE_URL+'/rest/v1/rpc/bibi_ai_pause_claude',{p_token:env.BIBI_API_TOKEN,p_run_id:id}]]);
  }finally{globalThis.fetch=native;}
});

test('legacy DB reports a revision-bound Claude pause via its existing release route',async()=>{
  const native=globalThis.fetch;let storedError=null,latest=7;
  globalThis.fetch=async(url,opts)=>{
    if(url.endsWith('pause_claude'))return Response.json({code:'PGRST202'},{status:404});
    if(url.endsWith('fail')){storedError=JSON.parse(opts.body).p_error;return Response.json({ok:true});}
    return Response.json({state:'failed',error:storedError,revision:latest,processed_revision:6,live_run:id});
  };
  try{
    const pause=await worker.fetch(post('pause',{run_id:id,revision:7},auth),env,{});
    assert.equal(pause.status,200);
    const getStatus=()=>worker.fetch(new Request(origin+'/api/analysis/status',{headers:{Cookie:'bibi_session='+session}}),env,{});
    const current=await (await getStatus()).json();
    assert.equal(current.state,'waiting_claude');
    assert.equal(current.error,null);
    assert.equal(current.live_run,id);
    latest=8;
    assert.equal((await (await getStatus()).json()).state,'waiting');
    await worker.fetch(post('fail',{run_id:id,error:'private message'},auth),env,{});
    assert.equal((await (await getStatus()).json()).state,'failed');
    assert.ok(!storedError.includes('private message'));
  }finally{globalThis.fetch=native;}
});

test('Claude pause renders as waiting and keeps the live snapshot selected',async()=>{
  const script=readFileSync(new URL('../source/대시보드/analysis-client.js',import.meta.url),'utf8');
  const children=[];
  const box={replaceChildren(){children.length=0;},append(...elements){children.push(...elements);}};
  let state={state:'waiting_claude',pending:12,revision:9,processed_revision:8,live_run:id};
  const context={
    document:{getElementById:()=>box,createElement:()=>({style:{}})},
    addEventListener(){},dispatchEvent(){},setInterval(){},AbortSignal,Event,
    fetch:async()=>Response.json(state),
  };
  context.window=context;
  runInNewContext(script,context);
  await context.BIBI_ANALYSIS.ready;
  assert.equal(children[0].textContent,'Claude 응답 대기');
  assert.match(children[1].textContent,/대기 12건/);
  assert.equal(context.BIBI_ANALYSIS.assetUrl('mdl.json'),'mdl.json?ai_run='+id);
  state={...state,state:'failed'};
  await context.BIBI_ANALYSIS.refresh();
  assert.match(children[0].textContent,/분석 중단/);
  assert.equal(context.BIBI_ANALYSIS.assetUrl('mdl.json'),'mdl.json?ai_run='+id);
});
