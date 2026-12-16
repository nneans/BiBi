import assert from 'node:assert/strict';
import {createHash} from 'node:crypto';
import test from 'node:test';
import {gzipSync} from 'node:zlib';
import sitesWorker, {createDashboardWorker} from '../worker/handler.mjs';
import {issueSession} from '../worker/password.mjs';
import {readSitesManifest} from '../scripts/prepare-cloudflare.mjs';

const origin = 'https://company-dashboard.example';
const env = {
  BIBI_PASSWORD_VERIFIER: 'a'.repeat(32)+':'+'b'.repeat(64), BIBI_SESSION_SECRET:'test-session-secret-'.repeat(3),
  BIBI_WORKER_TOKEN:'test-worker-secret-'.repeat(3), BIBI_API_TOKEN:'c'.repeat(64),
  SUPABASE_URL:'https://example.supabase.co', SUPABASE_PUBLISHABLE_KEY:'test-key',
};
const cookie = 'bibi_session=' + await issueSession(env);
const release = 'a'.repeat(64), html = 'text/html; charset=utf-8', json = 'application/json; charset=utf-8';
const files = {'/index.html':html,'/img.json':json,'/operations-client.js':'text/javascript; charset=utf-8',
  '/m/s00.json':json,'/asp.json':json};
const worker = createDashboardWorker({package_sha:release,files});
const sha = bytes => createHash('sha256').update(bytes).digest('hex');

test('Cloudflare requests require the dashboard password before any private database read', async t => {
  const paths = ['/index.html', '/img.json', '/operations-client.js', '/m/s00.json?ai_run=baseline', '/asp.json'];
  const load = t.mock.method(globalThis,'fetch',async () => { throw Error('Unauthorized fetch'); });
  for (const pathname of paths) {
    const res = await worker.fetch(new Request(origin + pathname), env, {});
    assert.equal(res.status, pathname === '/index.html' ? 200 : 401);
    assert.ok(!(await res.text()).includes('private'));
  }
  const unavailable = await worker.fetch(new Request(origin+'/m/s00.json'), {...env,BIBI_SESSION_SECRET:''}, {});
  assert.equal(unavailable.status, 503);
  assert.equal(load.mock.callCount(),0);
});

test('authenticated RPC streams the stored gzip with its original MIME and without edge caching', async t => {
  const load = t.mock.method(globalThis,'fetch',async () => {
    return new Response(gzipSync('fixture asset'), {headers:{'content-type':'application/octet-stream','cache-control':'public, max-age=86400',
      'cdn-cache-control':'public','cloudflare-cdn-cache-control':'public','etag':'"secret-version"','set-cookie':'injected=1'}});
  });
  const headers = {Cookie:cookie,Authorization:'unrelated','If-None-Match':'"secret-version"'};
  const path = '/m/s00.json?ai_run=baseline';
  const model = await worker.fetch(new Request(origin+path,{headers}), env, {});
  assert.equal(await model.text(), 'fixture asset');
  assert.equal(model.headers.get('content-type'),json);
  assert.equal(model.headers.get('content-encoding'),null);
  assert.equal(model.headers.get('cache-control'),'private, no-store');
  assert.equal(model.headers.get('cdn-cache-control'),'no-store');
  assert.equal(model.headers.get('cloudflare-cdn-cache-control'),'no-store');
  assert.equal(model.headers.get('etag'),null);
  assert.doesNotMatch(model.headers.get('set-cookie'),/injected/);
  const head = await worker.fetch(new Request(origin+'/',{headers,method:'HEAD'}),env,{});
  assert.equal(await head.text(),'');
  assert.equal(head.headers.get('content-type'),html);
  for (const [index,key] of ['/m/s00.json','/index.html'].entries()) {
    const [url,options] = load.mock.calls[index].arguments;
    assert.equal(url,env.SUPABASE_URL+'/rest/v1/rpc/bibi_company_asset');
    assert.equal(options.method,'POST');
    assert.equal(options.redirect,'manual');
    assert.deepEqual(options.headers,{apikey:env.SUPABASE_PUBLISHABLE_KEY,'content-type':'application/json',
      accept:'application/octet-stream','accept-encoding':'identity'});
    assert.deepEqual(JSON.parse(options.body),{p_token:env.BIBI_API_TOKEN,p_release:release,p_path:key});
  }
  assert.equal((await worker.fetch(new Request(origin+path),env,{})).status,401);
  assert.equal((await worker.fetch(new Request(origin+'/unknown.json',{headers}),env,{})).status,404);
  assert.equal(load.mock.callCount(),2);
});

test('Cloudflare hosting preserves dynamic model, shared API and analysis PC auth routing', async t => {
  const database = t.mock.method(globalThis,'fetch',async (url) => {
    assert.match(url,/test|example\.supabase\.co/);
    if (url.endsWith('/bibi_ai_asset_get')) return Response.json({body:gzipSync('live model').toString('base64'),run_id:'fixture-live'});
    if (url.endsWith('/bibi_status')) return Response.json({revision:42,count:10});
    throw new Error('Unexpected database request');
  });
  const model = await worker.fetch(new Request(origin+'/mdl.json',{headers:{cookie}}),env,{});
  assert.match(model.headers.get('cache-control'),/no-store/);
  assert.equal(model.headers.get('x-bibi-ai-run'),'fixture-live');
  assert.equal(await model.text(),'live model');
  const shared = await worker.fetch(new Request(origin+'/api/shared/status',{headers:{cookie}}),env,{});
  assert.deepEqual(await shared.json(),{revision:42,count:10});
  const denied = await worker.fetch(new Request(origin+'/api/analysis/worker/training-examples',{headers:{cookie}}),env,{});
  assert.equal(denied.status,401);
  assert.equal(database.mock.callCount(),2);
});

function archiveFixture(change = () => {}, baseline = null) {
  const paths = ['/index.html','/analysis-client.js','/operations-client.js','/shared-client.js','/metrics.js',
    '/img.json','/mdl.json','/asp.json','/fl/s00.json','/mk/s00.json','/m/s00.json'];
  const assets = Object.fromEntries(paths.map(name => [name,{
    type:name.endsWith('.html')?html:name.endsWith('.js')?files['/operations-client.js']:json,
    body:gzipSync(name === '/asp.json' ? JSON.stringify({order:['test'],shard:{test:0}}) : 'private fixture').toString('base64'),
  }]));
  change(assets);
  return `const ASSETS = ${JSON.stringify(assets)};\nconst baselineIndexAsset = ${JSON.stringify(baseline)};\n`;
}

test('Sites preparer emits only MIME and the stable digest of ordinal paths plus original compressed hashes', () => {
  let original;
  const result = readSitesManifest(archiveFixture(initial => { original=initial; }) + '\nthrow Error("do not execute this bundle");');
  const paths = Object.keys(original).sort();
  assert.deepEqual(Object.keys(result.files),paths);
  assert.equal(result.files['/m/s00.json'],json);
  assert.equal(result.package_sha,sha(paths.map(p => p+'\t'+sha(Buffer.from(original[p].body,'base64'))).join('\n')));
  assert.doesNotMatch(JSON.stringify(result),/private fixture|"body"/);
  assert.throws(() => readSitesManifest(archiveFixture(fixture => { fixture['/../private-file'] = fixture['/img.json']; })),/Unexpected file/);
  assert.throws(() => readSitesManifest(archiveFixture(fixture => { delete fixture['/m/s00.json']; })),/Missing private analysis shard/);
  assert.throws(() => readSitesManifest(archiveFixture(fixture => {
    fixture['/asp.json'].body = gzipSync('private invalid text').toString('base64');
  })), {message:'Invalid JSON in private analysis shard index.'});
  assert.throws(() => readSitesManifest(archiveFixture(undefined,{body:'private data'})),/requires a private baseline index/);
});

test('a wrong upstream response is private and the original Sites handler does not use the new RPC', async t => {
  const load = t.mock.method(globalThis,'fetch',async () => Response.json({message:'private database diagnostic'}));
  const request = new Request(origin+'/img.json',{headers:{cookie}});
  const result = await worker.fetch(request,env,{});
  assert.equal(result.status,503);
  assert.equal(result.headers.get('cache-control'),'private, no-store');
  assert.doesNotMatch(await result.text(),/private database diagnostic/);
  await sitesWorker.fetch(request,env,{});
  assert.equal(load.mock.callCount(),1);
});

test('Supabase asset redirects are rejected without following them or disclosing their target', async t => {
  const load = t.mock.method(globalThis,'fetch',async () => new Response(null,{
    status:307,headers:{location:'https://untrusted.example/private-redirect'},
  }));
  const response = await worker.fetch(new Request(origin+'/img.json',{headers:{cookie}}),env,{});
  assert.equal(response.status,503);
  assert.equal(response.headers.get('location'),null);
  assert.doesNotMatch(await response.text(),/untrusted\.example|private-redirect/);
  assert.equal(load.mock.callCount(),1);
  assert.equal(load.mock.calls[0].arguments[1].redirect,'manual');
});
