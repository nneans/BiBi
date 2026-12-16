import assert from 'node:assert/strict';
import {createHash} from 'node:crypto';
import fs from 'node:fs';
import path from 'node:path';
import {pathToFileURL} from 'node:url';
const spec=process.argv[2]||'@electric-sql/pglite';
const {PGlite}=await import(path.isAbsolute(spec)?pathToFileURL(spec).href:spec);
const sql=path.resolve(import.meta.dirname,'../supabase');
const migration=fs.readFileSync(path.join(sql,'20261124041820_keyword_display_aliases.sql'),'utf8');
const performance=fs.readFileSync(path.join(sql,'20261124042824_keyword_query_performance.sql'),'utf8');
const sha=s=>createHash('sha256').update(s).digest('hex');
const token='x'.repeat(64),release='7'.repeat(64);
const groups=[
  [1,'term-37ccd7d822c8','할인'],[2,'term-73f9d1d67199','세일'],
  [3,'term-2fbccbed35f7','안주'],[4,'term-c94a98f8ed0b','술안주']
].map(([number,id,label])=>({number,id,label,side:'p',pattern:'(?<![가-힣])'+label,hints:[label]}));
for(const before of [true,false]) {
  const db=new PGlite();
  const rpc=async(name,...params)=>(await db.query('select public.bibi_keyword_'+name+'('+params.map((_,i)=>'$'+(i+1)).join(',')+') as value',params)).rows[0].value;
  try {
    await db.exec('create role anon;create role authenticated;create role service_role;');
    for(const n of fs.readdirSync(sql).filter(f=>/^(001_|002_|003_|006_|007_|008_|20261124023415)/.test(f)).sort()){
      await db.exec(fs.readFileSync(path.join(sql,n),'utf8'));
    }
    if(before){await db.exec(migration);await db.exec(performance);}
    await db.query('update public.bibi_control set token_hash=$1 where singleton',[sha(token)]);
    const raw=JSON.stringify([['1','prod','2026-01-01',5,'할인 세일 안주 술안주',[1,2,3,4]],
      ['2','prod','2026-01-01',5,'할인 술안주',[1,4]],['3','prod','2026-02-01',5,'세일',[2]]]);
    await rpc('begin_import',token,release,3,JSON.stringify(groups),JSON.stringify([['prod','합성','새우']]),JSON.stringify([[0,3,sha(raw)]]));
    await rpc('put_import',token,release,0,raw);
    await rpc('publish_import',token,release);
    if(!before)await db.exec(migration);
    for(const [k,rid,text] of [['a','4','세일 할인'],['duplicate','4','세일 할인'],['old','1','할인'],['b','5','술안주 안주']]){
      await db.query('insert into public.bibi_reviews(key_hash,review_key,data) values($1,$2,$3)',[sha(k),k,JSON.stringify({review_id:rid,r:5,pid:'prod',name:'합성',t:Date.UTC(2026,0,2),txt:text})]);
    }
    if(!before)await db.exec(performance);
    const args=[token,'2026-01','2026-02','새우','prod','all'];
    const rank=await rpc('rank',...args,null);
    assert.deepEqual(rank.p.map(x=>[x.label,x.reviews]),[['할인·세일',4],['안주·술안주',3]]);
    assert.deepEqual((await rpc('rank',token,'2026-01','2026-01',null,null,'all',null)).p.map(x=>x.reviews),[3,3]);
    assert.deepEqual((await rpc('rank',...args.slice(0,5),'upload',null)).p.map(x=>x.reviews),[2,1]);
    for(const group of [groups[0].id,groups[1].id]){
      const f=await rpc('reviews',...args,rank.revision,'p',group,null,2);
      const l=await rpc('reviews',...args,rank.revision,'p',group,f.next_cursor,2);
      assert.equal(f.total,4);
      assert.equal(l.next_cursor,null);
      assert.equal(new Set([...f.rows,...l.rows].map(r=>r.id)).size,4);
      for(const r of [...f.rows,...l.rows])assert.match(r.text.slice(r.matches[0].start,r.matches[0].end),/할인|세일/);
    }
    assert.equal((await db.query('select array_agg(num order by num) ids from bibi_kw.groups')).rows[0].ids.length,4);
    assert.equal((await db.query("select tags from bibi_kw.history where rid='1'")).rows[0].tags.length,4);
    assert.deepEqual((await rpc('rank',token,'2026-01','2026-02',null,'prod','all',null)).p,rank.p);
    await db.query("delete from public.bibi_reviews where key_hash=(select key_hash from bibi_kw.canonical_upload where rid='4')");
    assert.deepEqual((await rpc('rank',...args,null)).p,rank.p);
    await db.query("update public.bibi_reviews set data=jsonb_set(data,'{r}','4') where data->>'review_id'='4'");
    assert.equal((await rpc('rank',...args,null)).p.find(r=>r.label==='할인·세일').reviews,3);
    await db.query('delete from public.bibi_reviews');
    assert.deepEqual((await rpc('rank',...args,null)).p.map(r=>r.reviews),[3,2]);
    assert.deepEqual((await rpc('rank',...args.slice(0,5),'upload',null)).p,[]);
  } finally {await db.close();}
}
console.log('Verified merged display counts and originals for both historical installation orders, alternate IDs, dates, uploads and duplicate reviews.');
