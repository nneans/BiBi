import test from 'node:test';
import assert from 'node:assert/strict';
import worker from '../worker/handler.mjs';
import {issueSession} from '../worker/password.mjs';

const origin = 'https://dashboard.example';
const id = 'ea34be06-0000-4000-8000-000000000001';
const visitor = '5cab3350-0000-4000-8000-000000000001';
const env = {
  SUPABASE_URL: 'https://test.supabase.co', SUPABASE_PUBLISHABLE_KEY: 'test-key', BIBI_API_TOKEN: 'a'.repeat(64),
  BIBI_PASSWORD_VERIFIER: 'a'.repeat(32)+':'+'b'.repeat(64), BIBI_SESSION_SECRET: 'test-session-secret-'.repeat(3),
  BIBI_WORKER_TOKEN: 'test-worker-secret-'.repeat(3),
};
const session = await issueSession(env);
const input = {id,review_key:'#review-123',decision:'correct',evidence:[{aspect:'delivery',quote:'배송이 늦었어요'}]};
const request = (url, body, headers = {}) => new Request(origin+url, {
  method: body === undefined ? 'GET' : 'POST',
  headers: {Cookie:'bibi_session='+session+'; bibi_visitor='+visitor,Origin:origin,'Content-Type':'application/json',...headers},
  body: body === undefined ? undefined : JSON.stringify(body),
});

test('shared password authorizes same-origin correction proposals with canonical arguments', async t => {
  const fetch = t.mock.method(globalThis,'fetch',async () => Response.json({id,status:'pending'}));
  for (const req of [request('/api/review-corrections/submit',input,{Cookie:''}),
                     request('/api/review-corrections/submit',input,{Origin:'https://another.example'})]) {
    const res = await worker.fetch(req,env,{});
    assert.ok([401,403].includes(res.status));
  }
  for (const body of [{...input,review_id:'forged'}, {...input,source_text_sha256:'f'.repeat(64)},
                      {...input,evidence:[{aspect:'unknown',quote:'테스트'}]},
                      {...input,evidence:[...input.evidence,...input.evidence]}, {...input,decision:'dismiss'}]) {
    assert.equal((await worker.fetch(request('/api/review-corrections/submit',body),env,{})).status,400);
  }
  assert.equal(fetch.mock.callCount(),0);
  const res = await worker.fetch(request('/api/review-corrections/submit',input),env,{});
  assert.deepEqual(await res.json(),{id,status:'pending'});
  const [url, options] = fetch.mock.calls[0].arguments;
  assert.match(url,/\/bibi_review_submit$/);
  assert.deepEqual(JSON.parse(options.body),{
    p_token: env.BIBI_API_TOKEN, p_id:id, p_actor:'visitor:'+visitor, p_review_key:input.review_key,
    p_decision:input.decision, p_evidence:input.evidence,
  });
});

test('same-origin dashboard sessions can confirm and reject without a separate key', async t => {
  const fetch = t.mock.method(globalThis,'fetch',async (_url,options) => {
    const {p_id,p_approved} = JSON.parse(options.body);
    return Response.json({id:p_id,status:p_approved?'confirmed':'rejected'});
  });
  const path = '/api/review-corrections/decide';
  const decisions = [{id,approved:true},{id:'ea34be06-0000-4000-8000-000000000002',approved:false}];
  for (const body of decisions) {
    assert.equal((await worker.fetch(request(path,body,{Cookie:''}),env,{})).status,401);
    assert.equal((await worker.fetch(request(path,body,{Origin:'https://another.example'}),env,{})).status,403);
    assert.equal((await worker.fetch(request(path,body,{Origin:''}),env,{})).status,403);
  }
  assert.equal(fetch.mock.callCount(),0);
  for (const [index,body] of decisions.entries()) {
    const res = await worker.fetch(request(path,body),env,{});
    assert.equal(res.status,200);
    assert.deepEqual(await res.json(),{id:body.id,status:body.approved?'confirmed':'rejected'});
    const [url,options] = fetch.mock.calls[index].arguments;
    assert.match(url,/\/bibi_review_decide$/);
    assert.deepEqual(JSON.parse(options.body),{
      p_token:env.BIBI_API_TOKEN,p_id:body.id,p_actor:'visitor:'+visitor,p_approved:body.approved,
    });
  }
});

test('new quantity evidence supports three subreasons and retains legacy evidence shape', async t => {
  const route = '/api/review-corrections/submit';
  const load = t.mock.method(globalThis, 'fetch', async () => Response.json({id,status:'pending'}));
  const typed = ['size','weight','count'].map(subreason => ({aspect:'quantity',quote:'한 번 나온 근거',subreason}));
  const legacy = {aspect:'quantity',quote:'예전 근거'};
  for (const evidence of [[legacy], [...typed,legacy]]) {
    assert.equal((await worker.fetch(request(route,{...input,evidence}),env,{})).status,200);
    assert.deepEqual(JSON.parse(load.mock.calls.at(-1).arguments[1].body).p_evidence,evidence);
  }
  for (const evidence of [[{...typed[0],aspect:'taste'}],[{...typed[0],subreason:'invented'}],
                         [{...typed[0],subreason:null}],[typed[0],typed[0]]]) {
    assert.equal((await worker.fetch(request(route,{...input,evidence}),env,{})).status,400);
  }
  assert.equal(load.mock.callCount(),2);
});

test('list is bounded and an absent migration returns a safe readiness error', async t => {
  const fetch = t.mock.method(globalThis,'fetch',async () => Response.json({code:'PGRST202',details:'private DB diagnostics'},{status:404}));
  const path = '/api/review-corrections/list';
  assert.equal((await worker.fetch(request(path+'?state=unknown'),env,{})).status,400);
  const res = await worker.fetch(request(path+'?state=confirmed&cursor='+id),env,{});
  assert.equal(res.status,503);
  assert.equal(res.headers.get('cache-control'),'private, no-store');
  const [url,options] = fetch.mock.calls[0].arguments;
  assert.match(url,/\/bibi_review_list$/);
  assert.deepEqual(JSON.parse(options.body),{p_token:env.BIBI_API_TOKEN,p_state:'confirmed',p_cursor:id,p_limit:25});
  const result = await res.json();
  assert.equal(result.code,'review_corrections_unavailable');
  assert.ok(!JSON.stringify(result).includes('private DB diagnostics'));
});

test('only the analysis worker bearer may fetch a correction snapshot for a claim', async t => {
  const fetch = t.mock.method(globalThis,'fetch',async () => Response.json({revision:3,count:0,corrections:[],next_cursor:null}));
  const path = '/api/analysis/worker/corrections';
  assert.equal((await worker.fetch(request(path,{run_id:id}),env,{})).status,401);
  const headers = {Authorization:'Bearer '+env.BIBI_WORKER_TOKEN,Cookie:''};
  assert.equal((await worker.fetch(request(path,{run_id:id,revision:3},headers),env,{})).status,400);
  const response = await worker.fetch(request(path,{run_id:id,cursor:null},headers),env,{});
  assert.equal(response.status,200);
  const [url,options] = fetch.mock.calls[0].arguments;
  assert.match(url,/\/bibi_ai_corrections$/);
  assert.deepEqual(JSON.parse(options.body),{p_token:env.BIBI_API_TOKEN,p_run_id:id,p_cursor:null,p_limit:100});
});

test('the training export requires the separate worker bearer and a pinned continuation', async t => {
  const snapshot = {revision:13,generation:2,processed_revision:11};
  const payload = {schema:1,...snapshot,snapshot,count:0,unresolved_count:0,corrections:[],rows:[],next_cursor:null};
  const fetch = t.mock.method(globalThis,'fetch',async () => Response.json(payload));
  const path = '/api/analysis/worker/training-examples';
  const headers = {Authorization:'Bearer '+env.BIBI_WORKER_TOKEN,Cookie:''};
  assert.equal((await worker.fetch(request(path,{}),env,{})).status,401);
  assert.equal((await worker.fetch(request('/api/review-corrections/training-examples',{}),env,{})).status,404);
  for (const body of [{cursor:id},{snapshot},{cursor:id,snapshot:{...snapshot,generation:'2'}},
                      {cursor:id,snapshot:{...snapshot,processed_revision:14}},{limit:99}]) {
    assert.equal((await worker.fetch(request(path,body,headers),env,{})).status,400);
  }
  assert.equal(fetch.mock.callCount(),0);
  const first = await worker.fetch(request(path,{},headers),env,{});
  assert.equal(first.status,200);
  assert.equal(first.headers.get('cache-control'),'private, no-store');
  assert.deepEqual(await first.json(),payload);
  const continued = await worker.fetch(request(path,{cursor:id,snapshot},headers),env,{});
  assert.equal(continued.status,200);
  const [url, options] = fetch.mock.calls[1].arguments;
  assert.match(url,/\/bibi_ai_training_examples$/);
  assert.deepEqual(JSON.parse(options.body),{
    p_token: env.BIBI_API_TOKEN,p_cursor:id,p_revision:13,p_generation:2,p_processed_revision:11,p_limit:25,
  });
  assert.ok(!JSON.stringify(options).includes(env.BIBI_WORKER_TOKEN));
});
