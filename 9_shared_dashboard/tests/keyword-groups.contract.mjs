// Use an installed PGlite module, e.g. node tests/keyword-groups.contract.mjs @electric-sql/pglite.
import assert from 'node:assert/strict';
import {createHash} from 'node:crypto';
import fs from 'node:fs';
import path from 'node:path';
import {pathToFileURL} from 'node:url';
const spec=process.argv[2]||'@electric-sql/pglite';
const {PGlite}=await import(path.isAbsolute(spec)?pathToFileURL(spec).href:spec);
const db=new PGlite();
const sql=path.resolve(import.meta.dirname,'../supabase');
const query=(statement,params=[])=>db.query(statement,params);
const sha=s=>createHash('sha256').update(s).digest('hex');
try {
  await db.exec('create role anon;create role authenticated;create role service_role;');
  for(const name of fs.readdirSync(sql).filter(f=>/^(001_|002_|003_|006_|007_|008_|20261124023415)/.test(f)).sort()){
    await db.exec(fs.readFileSync(path.join(sql,name),'utf8'));
  }
  const token='x'.repeat(64), release='a'.repeat(64), groups=[
    {number:1,side:'p',id:'size',label:'크기·사이즈',pattern:'크기|사이즈',hints:['크기','사이즈']},
    {number:2,side:'n',id:'weight',label:'중량·무게',pattern:'중량|무게',hints:['중량','무게']},
  ];
  await query('update public.bibi_control set token_hash=$1 where singleton',[sha(token)]);
  const rpc=async(name,...params)=>(await db.query('select public.bibi_keyword_'+name+'('+params.map((_,i)=>'$'+(i+1)).join(',')+') as value',params)).rows[0].value;
  const insert=async(k,rid,r,text,pid='p')=>query('insert into public.bibi_reviews(key_hash,review_key,data) values($1,$2,$3)',[sha(k),k,JSON.stringify({pid,name:'합성 새우',r,raw_txt:text,t:Date.UTC(2026,0,1),review_id:rid})]);
  const raw=JSON.stringify([['100','p','2026-01-01',5,'🐟 크기와 사이즈',[1,1]],['101','p','2026-01-01',2,'중량 무게',[2]],['102','p','2026-02-01',4,null,[]]]);
  await insert('before','200',5,'사이즈 미리 저장');
  await rpc('begin_import',token,release,3,JSON.stringify(groups),JSON.stringify([['p','합성 상품','새우']]),JSON.stringify([[0,3,sha(raw)]]));
  await assert.rejects(rpc('rank',token,'2026-01','2026-02',null,null,'all',null),e=>e.code==='PT503');
  await rpc('put_import',token,release,0,raw);
  await rpc('put_import',token,release,0,raw);
  await assert.rejects(rpc('publish_import',token,release),e=>e.code==='22023');
  assert.equal((await rpc('backfill',token,release,'',200)).processed,1);
  await rpc('publish_import',token,release);
  await insert('dup baseline','100',5,'사이즈');
  await insert('a','201',5,'크기 크기 사이즈');
  await insert('b','201',5,'크기 크기 사이즈');
  await insert('weight','202',2,'무게와 중량','new');
  const args=[token,'2026-01','2026-02',null,null,'all'];
  const rank=await rpc('rank',...args,null);
  assert.deepEqual(rank.p,[{id:'size',label:'크기·사이즈',reviews:3}]);
  assert.equal(rank.n[0].reviews,2);
  const first=await rpc('reviews',...args,rank.revision,'p','size',null,2);
  const last=await rpc('reviews',...args,rank.revision,'p','size',first.next_cursor,2);
  assert.equal(first.total,3);assert.equal(last.rows.length,1);assert.equal(last.next_cursor,null);
  const reviews=[...first.rows,...last.rows];
  assert.equal(new Set(reviews.map(v=>v.id)).size,3);
  const baseline=reviews.find(v=>v.id==='100');
  assert.equal(baseline.text,'🐟 크기와 사이즈');assert.deepEqual(baseline.matches,[{start:3,end:5}]);
  assert.equal((await rpc('rank',token,'2026-01','2026-01','새우','new','upload',null)).n[0].reviews,1);
  assert.deepEqual((await rpc('rank',token,'2026-02','2026-02',null,null,'all',null)).p,[]);
  assert.equal((await rpc('rank',token,'2026-01','2026-02',null,null,'upload',null)).p[0].reviews,3);
  await query('update public.bibi_control set revision=revision+1 where singleton');
  await assert.rejects(rpc('reviews',...args,rank.revision,'p','size',first.next_cursor,2),e=>e.code==='40001');
  await assert.rejects(rpc('rank','bogus',...args.slice(1),null),e=>e.code==='42501');
  await db.exec('set role anon');
  await assert.rejects(query('select * from bibi_kw.history'),e=>e.code==='42501');
  assert.equal((await rpc('rank',...args,null)).p[0].reviews,3);
  await db.exec('reset role');
  await query('delete from public.bibi_reviews');
  assert.equal((await rpc('rank',...args,null)).p[0].reviews,1);
  console.log('Verified historical/upload deduplication, subgroup/category scope, original text, UTF-16 evidence, paging, revision changes, idempotence, password boundary and deletion.');
} finally {await db.close();}
