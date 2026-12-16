import test from 'node:test';
import assert from 'node:assert/strict';
import dashboard from '../worker/handler.mjs';
import {issueSession} from '../worker/password.mjs';

const env = {
  SUPABASE_URL:'https://fixture.supabase.co', SUPABASE_PUBLISHABLE_KEY:'fixture-publishable',
  BIBI_API_TOKEN:'a'.repeat(64), BIBI_PASSWORD_VERIFIER:'1'.repeat(32)+':'+'0'.repeat(64),
  BIBI_SESSION_SECRET:'local-fixture-'.repeat(4),
};
const cookie = 'bibi_session='+await issueSession(env);
const request = (path, headers={Cookie:cookie}) => new Request('https://dashboard.example/api/keywords/'+path,{headers});
const scope = 'from=2026-01&to=2026-11&category='+encodeURIComponent('새우')+'&product=p1&source=all';

test('keyword ranks and original text pages have the same authenticated scope', async t => {
  const fetch = t.mock.method(globalThis,'fetch',async u => Response.json(u.endsWith('_rank') ? {p:[],n:[]} : {rows:[],next_cursor:null}));
  for (const path of ['rank?'+scope,'reviews?'+scope+'&group=size&side=n']) {
    assert.equal((await dashboard.fetch(request(path,{}),env,{})).status,401);
  }
  assert.equal(fetch.mock.callCount(),0);
  for (const path of ['rank?'+scope,'reviews?'+scope+'&group=size&side=n']) {
    const res = await dashboard.fetch(request(path),env,{});
    assert.equal(res.status,200);
    assert.match(res.headers.get('cache-control'),/no-store/);
  }
  assert.deepEqual(fetch.mock.calls.map(({arguments:[,options]})=> {
    const {p_from,p_to,p_category,p_product,p_source,p_token} = JSON.parse(options.body);
    return [p_from,p_to,p_category,p_product,p_source,p_token===env.BIBI_API_TOKEN];
  }),Array(2).fill(['2026-01','2026-11','새우','p1','all',true]));
});

test('malformed month, range, cohort and page limit fail before the data source',async t => {
  const fetch=t.mock.method(globalThis,'fetch',()=>{throw Error('unexpected request');});
  for(const path of ['rank?from=2026-13&to=2026-12','rank?from=2026-03&to=2026-02',
    'reviews?'+scope+'&group=size&side=q','reviews?'+scope+'&group=size&side=p&limit=10000']) {
    assert.equal((await dashboard.fetch(request(path),env,{})).status,400);
  }
  assert.equal(fetch.mock.callCount(),0);
});

test('all-star and individual rating ranks use the same scope and rating as their originals', async t => {
  const fetch = t.mock.method(globalThis,'fetch', async () => Response.json({rows:[]}));
  for (const rating of [null,1,2,3,4,5]) {
    const suffix = rating === null ? '' : '&rating='+rating;
    for (const [route, name] of [['rank','rank'],['reviews','reviews']]) {
      const query = 'ratings/'+route+'?'+scope+suffix+(route==='reviews'?'&group=size&revision=snapshot':'');
      assert.equal((await dashboard.fetch(request(query,{}),env,{})).status,401);
      const response = await dashboard.fetch(request(query),env,{});
      assert.equal(response.status,200);
      assert.match(response.headers.get('cache-control'),/no-store/);
      const [url,options] = fetch.mock.calls.at(-1).arguments;
      assert.ok(url.endsWith('/bibi_star_keyword_'+name));
      const args = JSON.parse(options.body);
      assert.equal(args.p_rating,rating);
      assert.equal(args.p_product,'p1');
      assert.equal(args.p_category,'새우');
      assert.equal('p_side' in args,false);
      if (route==='reviews') assert.equal(args.p_revision,'snapshot');
    }
  }
  assert.equal(fetch.mock.callCount(),12);
});

test('rating filters reject invalid, repeated or mixed cohort parameters before the database', async t => {
  const fetch = t.mock.method(globalThis,'fetch',()=> {throw Error('unexpected request');});
  for (const suffix of ['rating=0','rating=6','rating=4.5','rating=','rating=4&rating=5','side=n']) {
    assert.equal((await dashboard.fetch(request('ratings/rank?'+scope+'&'+suffix),env,{})).status,400);
  }
  assert.equal(fetch.mock.callCount(),0);
});
