import test from 'node:test';
import assert from 'node:assert/strict';
import worker from '../worker/handler.mjs';
import {issueSession} from '../worker/password.mjs';
const origin='https://dashboard.example';
function request(path,body,extra={}) { return new Request(origin+path,{method:body===undefined?'GET':'POST',headers:{Cookie:'bibi_session='+session+'; bibi_visitor=11111111-2222-4333-8444-555555555555',Origin:origin,'Content-Type':'application/json',...extra},body:body===undefined?undefined:JSON.stringify(body)}); }
const env={SUPABASE_URL:'https://test.supabase.co',SUPABASE_PUBLISHABLE_KEY:'test-key',BIBI_API_TOKEN:'a'.repeat(64),BIBI_PASSWORD_VERIFIER:'a'.repeat(32)+':'+'b'.repeat(64),BIBI_SESSION_SECRET:'test-secret-'.repeat(5)};
const session=await issueSession(env);
test('password-authorized visitors can read shared data without a ChatGPT account',async()=>{
  const original=globalThis.fetch;globalThis.fetch=async()=>Response.json({revision:1,count:2});
  try {const res=await worker.fetch(request('/api/shared/status',undefined,{Cookie:'bibi_session='+session}),env,{});assert.equal(res.status,200);assert.deepEqual(await res.json(),{revision:1,count:2});assert.match(res.headers.get('set-cookie'),/bibi_visitor=/);}finally{globalThis.fetch=original;}
});
test('public visitors cannot clear shared reviews, even with a forged login header',async()=>{
  const original=globalThis.fetch;let calls=0;globalThis.fetch=async()=>{calls++;throw Error('unexpected database access')};
  try {for(const headers of [{},{'oai-authenticated-user-id':'owner'}]){const res=await worker.fetch(request('/api/shared/clear',{},headers),env,{});assert.equal(res.status,403);}assert.equal(calls,0);}finally{globalThis.fetch=original;}
});
test('cross-origin writes cannot change shared data',async()=>{
  const res=await worker.fetch(request('/api/shared/clear',{}, {Origin:'https://other.example'}),env,{});
  assert.equal(res.status,403);
});
test('missing server configuration is an explicit error',async()=>{
  const res=await worker.fetch(request('/api/shared/status'),{...env,SUPABASE_URL:''},{});
  assert.equal(res.status,503);
  assert.match((await res.json()).error,/연결/);
});
test('invalid upload input is rejected before a database call',async()=>{
  const original=globalThis.fetch;let calls=0;
  globalThis.fetch=async()=>{calls++;throw Error('unexpected call');};
  try {const res=await worker.fetch(request('/api/shared/start',{id:'bad',meta:{},chunks:1}),env,{});assert.equal(res.status,400);assert.equal(calls,0);}finally{globalThis.fetch=original;}
});
test('RPC arguments use the anonymous browser session and server secret, ignoring client identity fields',async()=>{
  const original=globalThis.fetch;let sent;
  globalThis.fetch=async(url,options)=>{sent={url,headers:options.headers,body:JSON.parse(options.body)};return Response.json({id:'ok'});};
  try {
    const res=await worker.fetch(request('/api/shared/start',{id:'a0000000-0000-4000-8000-000000000001',actor:'attacker',meta:{name:'a.csv',rows:1,added:1,dup:0,bad:0,hidden:0},chunks:1},{'oai-authenticated-user-id':'forged-owner'}),env,{});
    assert.equal(res.status,200);assert.equal(sent.body.p_actor,'visitor:11111111-2222-4333-8444-555555555555');assert.equal(sent.body.p_token,'a'.repeat(64));assert.equal(sent.headers.apikey,'test-key');
    assert.ok(sent.url.endsWith('/rest/v1/rpc/bibi_start'));assert.ok(!(await res.text()).includes('a'.repeat(64)));
  }finally{globalThis.fetch=original;}
});
test('oversized chunks and malformed reviews cannot reach the database',async()=>{
  const id='a0000000-0000-4000-8000-000000000001';
  for(const rows of [Array(501).fill(['#id',{}]),[['#id',{pid:'x',name:'x',txt:'x',r:0,t:Date.UTC(2026,9,14),m1:0,photo:0,rel:0}]]]){
    const res=await worker.fetch(request('/api/shared/chunk',{id,index:0,rows}),env,{});assert.equal(res.status,400);
  }
});
test('changed database revisions are surfaced as retryable conflicts',async()=>{
  const original=globalThis.fetch;globalThis.fetch=async()=>Response.json({code:'40001',message:'Data changed'},{status:400});
  try {const res=await worker.fetch(request('/api/shared/page?cursor=&revision=2'),env,{});assert.equal(res.status,409);assert.equal((await res.json()).code,'40001');}finally{globalThis.fetch=original;}
});
test('delta pages pin both revisions and keep the old full page aliases working',async()=>{
  const original=globalThis.fetch,calls=[];globalThis.fetch=async(url,options)=>{
    calls.push({route:url.split('/').at(-1),args:JSON.parse(options.body)});
    return Response.json({revision:5,history_revision:7,generation:1,delta_version:1,count:2,rows:[],files:[],next_cursor:null});
  };
  const cursor='b'.repeat(64);
  try{
    const delta=await worker.fetch(request('/api/shared/changes?since=2&history_since=4&generation=1&revision=5&history_revision=7&cursor=3:'+cursor),env,{});
    assert.equal(delta.status,200);assert.deepEqual(calls[0],{route:'bibi_changes',args:{p_token:env.BIBI_API_TOKEN,p_since:2,p_history_since:4,
      p_generation:1,p_cursor:'3:'+cursor,p_revision:5,p_history_revision:7,p_limit:500}});
    const full=await worker.fetch(request('/api/shared/page?p_cursor='+cursor+'&p_revision=5'),env,{});
    assert.equal(full.status,200);assert.deepEqual(calls[1],{route:'bibi_page',args:{p_token:env.BIBI_API_TOKEN,p_cursor:cursor,p_revision:5,p_limit:500}});
  }finally{globalThis.fetch=original;}
});
test('invalid bookmarks are rejected and a missing delta RPC explicitly permits legacy fallback',async()=>{
  const original=globalThis.fetch;let calls=0;globalThis.fetch=async()=>{
    calls++;return Response.json({code:'PGRST202',message:'private SQL detail'},{status:404});
  };
  try{
    for (const path of ['/api/shared/page?revision=9007199254740992','/api/shared/page?revision=2&p_revision=3',
      '/api/shared/changes?since=1&history_since=0&generation=0&revision=3',
      '/api/shared/changes?since=1&history_since=0&generation=0&cursor=2:'+'b'.repeat(64)]){
      assert.equal((await worker.fetch(request(path),env,{})).status,400);
    }
    assert.equal(calls,0);
    const unsupported=await worker.fetch(request('/api/shared/changes?since=1&history_since=0&generation=0'),env,{});
    assert.equal(unsupported.status,404);const body=await unsupported.json();
    assert.equal(body.code,'delta_unavailable');assert.ok(!JSON.stringify(body).includes('private SQL detail'));
  }finally{globalThis.fetch=original;}
});
test('upload chunks never forward a caller-supplied baseline membership flag',async()=>{
  const original=globalThis.fetch;let sent;globalThis.fetch=async(url,options)=>{
    sent=JSON.parse(options.body);return Response.json({saved:1});
  };
  const review={pid:'test',name:'fixture',r:5,txt:'Example',t:1792022400000,m1:0,photo:0,rel:0};
  try{
    assert.equal((await worker.fetch(request('/api/shared/chunk',{id:'a0000000-0000-4000-8000-000000000001',index:0,
      rows:[['#fixture',{...review,baseline_member:true}]]}),env,{})).status,200);
    assert.deepEqual(sent.p_rows,[['#fixture',review]]);
  }finally{globalThis.fetch=original;}
});
test('database errors do not disclose credentials or internal diagnostics',async()=>{
  const original=globalThis.fetch;globalThis.fetch=async()=>Response.json({code:'XX000',message:'secret='+env.BIBI_API_TOKEN},{status:500});
  try {const res=await worker.fetch(request('/api/shared/status'),env,{});assert.equal(res.status,502);assert.ok(!(await res.text()).includes(env.BIBI_API_TOKEN));}finally{globalThis.fetch=original;}
});
test('hosted HTML is decoded before returning through the Sites gateway',async()=>{
  const built=(await import('../dist/server/index.js')).default;
  const response=await built.fetch(request('/'),env,{});
  assert.equal(response.headers.get('content-encoding'),null,'gateway must receive uncompressed HTML');
  assert.match(await response.text(),/^<!doctype html>/i,'response body is HTML rather than gzip bytes');
});
