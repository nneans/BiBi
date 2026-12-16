import assert from 'node:assert/strict';
import {createHash} from 'node:crypto';
import fs from 'node:fs';
import path from 'node:path';
import {pathToFileURL} from 'node:url';

const spec=process.argv[2]||'@electric-sql/pglite';
const {PGlite}=await import(path.isAbsolute(spec)?pathToFileURL(spec).href:spec);
const sql=path.resolve(import.meta.dirname,'../supabase');
const baseFiles=fs.readdirSync(sql).filter(f=>/^(001_|002_|003_|006_|007_|008_|20261124023415|20261124041820|20261124042824)/.test(f)).sort();
const starSQL=fs.readFileSync(path.join(sql,'20261124043341_all_rating_keywords.sql'),'utf8');
const sha=data=>createHash('sha256').update(data).digest('hex');
const token='k'.repeat(64),base='a'.repeat(64),release='b'.repeat(64);
const groups=[
  {number:1,id:'size',label:'크기·사이즈',pattern:'크기|사이즈',hints:['크기','사이즈']},
  {number:2,id:'fresh',label:'신선·싱싱',pattern:'신선|싱싱',hints:['신선','싱싱']},
];
const products=[['p','합성 새우','새우'],['q','합성 오징어','해물']];
const oldReviews=[
  ['1','p','2026-01-01',1,'크기',[1]],['2','p','2026-01-01',2,null,[]],
  ['3','p','2026-01-01',3,null,[]],['4','p','2026-01-15',4,null,[]],
  ['5','q','2026-02-22',5,'싱싱',[2]],['6','q','2026-02-22',4,null,[]],
];
const rows=[['1',[1],null],['2',[],null],['3',[2],'신선'],['4',[1,1,2],'🐟 크기 사이즈 신선'],['5',[2],null],['6',[],null]];
for(const installBeforeBase of [false,true]){
  const db=new PGlite();
  const q=(s,args)=>db.query(s,args);
  const scalar=async(s,args)=>(await q(s,args)).rows[0].v;
  const rpc=(name,...args)=>scalar('select public.bibi_'+name+'('+args.map((_,i)=>'$'+(i+1)).join(',')+') v',args);
  const add=(key,rid,rating,body,pid='p')=>q('insert into public.bibi_reviews (key_hash,review_key,data) values($1,$2,$3)',
    [sha(key),key,JSON.stringify({pid,name:'합성',t:Date.UTC(2026,0,14),r:rating,txt:body,review_id:rid})]);
  const rank=(rating=null,source='all',category=null,product=null)=>rpc('star_keyword_rank',token,'2026-01','2026-02',category,product,source,null,rating);
  try{
    await db.exec('create role anon;create role authenticated;create role service_role;');
    for(const f of baseFiles)await db.exec(fs.readFileSync(path.join(sql,f),'utf8'));
    if(installBeforeBase)await db.exec(starSQL);
    await q('update public.bibi_control set token_hash=$1 where singleton',[sha(token)]);
    const legacy=JSON.stringify(oldReviews),newRows=JSON.stringify(rows);
    await rpc('keyword_begin_import',token,base,6,JSON.stringify(groups.map((g,i)=>({...g,side:i?'p':'n'}))),JSON.stringify(products),JSON.stringify([[0,6,sha(legacy)]]));
    await rpc('keyword_put_import',token,base,0,legacy);
    await rpc('keyword_publish_import',token,base);
    await add('old upload','7',4,'크기와 사이즈');
    await add('historical collision','1',4,'신선');
    if(!installBeforeBase)await db.exec(starSQL);
    await assert.rejects(rank(),e=>e.code==='PT503');
    await rpc('star_keyword_begin_import',token,release,base,6,JSON.stringify(groups),JSON.stringify([[0,6,sha(newRows)]]));
    await rpc('star_keyword_put_import',token,release,0,newRows);
    await rpc('star_keyword_put_import',token,release,0,newRows);
    await assert.rejects(rpc('star_keyword_publish_import',token,release),e=>e.code==='22023');
    let after='',processed=0;
    do{
      const page=await rpc('star_keyword_backfill',token,release,after,1);
      processed+=page.processed;after=page.next_cursor;
    }while(after);
    assert.equal(processed,2);
    await rpc('star_keyword_publish_import',token,release);
    const current=await rank();
    assert.equal(current.review_count,7);
    const stars=await Promise.all([1,2,3,4,5].map(r=>rank(r)));
    assert.deepEqual(stars.map(x=>x.review_count),[1,1,1,3,1]);
    for(const family of current.rows)assert.equal(stars.reduce((s,r)=>s+(r.rows.find(g=>g.id===family.id)?.reviews||0),0),family.reviews);
    assert.deepEqual(stars[3].rows.map(g=>[g.id,g.reviews]),[['size',2],['fresh',1]]);
    assert.equal((await rank(4,'upload')).review_count,2);
    assert.equal((await rank(4,'all','해물','q')).review_count,1);
    assert.deepEqual((await rank(4,'all',null,'q')).rows,[]);
    const original=(rating,bookmark,cursor,source='all')=>rpc('star_keyword_reviews',token,'2026-01','2026-02',null,null,source,bookmark,rating,'size',cursor,1);
    const first=await original(4,current.revision,null),second=await original(4,current.revision,first.next_cursor);
    assert.equal(first.total,2);assert.equal(second.next_cursor,null);
    assert.deepEqual([...first.rows,...second.rows].map(x=>x.id),['4','7']);
    assert.deepEqual(first.rows[0].matches,[{start:3,end:5}]);assert.equal(first.rows[0].text,rows[3][2]);
    assert.deepEqual((await original(1,current.revision,null)).rows.map(x=>x.text),['크기']);
    await add('new upload','8',5,'🐟 크기 신선 싱싱 사이즈');
    await add('legacy duplicate','8',5,'🐟 크기 신선 싱싱 사이즈');
    assert.equal((await rank()).review_count,8);
    await q("delete from public.bibi_reviews where key_hash=(select key_hash from bibi_kw.canonical_upload where rid='8')");
    assert.equal((await rank()).review_count,8);
    await q("update public.bibi_reviews set data=jsonb_set(data,'{r}','3') where data->>'review_id'='8'");
    assert.equal((await rank(3)).review_count,2);
    assert.equal((await rank(3)).rows.find(g=>g.id==='size')?.reviews,1);
    await q('update public.bibi_control set revision=revision+1 where singleton');
    await assert.rejects(original(4,current.revision,first.next_cursor),e=>e.code==='40001');
    await assert.rejects(rank(6),e=>e.code==='22023');
    await db.exec('set role anon');
    await assert.rejects(q('select * from bibi_star.docs'),e=>e.code==='42501');
    await assert.rejects(rpc('star_keyword_rank','wrong','2026-01','2026-02',null,null,'all',null,4),e=>e.code==='42501');
    assert.equal((await rank(4)).review_count,3);
    await db.exec('reset role');
    await q('delete from public.bibi_reviews');
    assert.equal((await rank()).review_count,6);
    assert.equal((await rank(null,'upload')).review_count,0);
    assert.equal((await rpc('keyword_rank',token,'2026-01','2026-02',null,null,'all',null)).p.length,1);
  }finally{await db.close();}
}
console.log('All-rating review counts, keyword unions, score-specific original pages, supplement reuse, upload canonicalization, auth and migration orders verified.');
