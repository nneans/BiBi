import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
import test from 'node:test';
import {runInNewContext} from 'node:vm';

class Element {
  children=[]; hidden=false; disabled=false; text=''; attributes={}; dataset={}; classList={toggle(){}};
  set textContent(s){this.text=String(s);this.children=[];}
  get textContent(){return this.text+this.children.map(x=>x.textContent).join('');}
  append(...nodes){this.children.push(...nodes);}
  replaceChildren(...nodes){this.text='';this.children=nodes;}
  setAttribute(k,v){this.attributes[k]=v;}
}
const flush=()=>new Promise(resolve=>setImmediate(resolve));
const all={from:'2025-01-01',to:'2026-12-31',product:null,category:null,source:'all',epoch:1,uploaded:2};
const summary={schema:1,analyzed:28,uploaded_at_analysis:2,catalogue:{p:['상품 P','새우',0],q:['상품 Q','생선',1]},products:{
  p:[['1','2026-05-03',5,['price','quantity'],['size'],false],['2','2026-05-01',4,['price'],[],true]],
  q:[['3','2026-05-02',4,['delivery'],[],false]]}};
const rows=[
  {id:'1',pid:'p',date:'2026-05-03',rating:5,text:'<b>작고 조금 비싸요.</b>',reasons:{quantity:['작고'],price:['조금 비싸요.']},subreasons:{size:['작고']}},
  {id:'2',pid:'p',date:'2026-05-01',rating:4,text:'다 좋지만 가격은 비싸요.',reasons:{price:['가격은 비싸요.']},subreasons:{}},
  {id:'3',pid:'q',date:'2026-05-02',rating:4,text:'배송이 늦었습니다.',reasons:{delivery:['배송이 늦었습니다.']},subreasons:{}},
];
async function harness(reply,snapshot='baseline'){
  const el={};
  const by=id=>el[id]??=new Element();
  for(const stars of ['all','4','5']){const b=new Element();b.dataset.stars=stars;by('hcRatings').append(b);}
  const window={BIBI_ASPECTS:{label:key=>({quantity:'크기·중량·수량',price:'가격·가성비',delivery:'배송'}[key])},BIBI_ANALYSIS:{snapshot,status:{revision:66,processed_revision:66},ready:Promise.resolve()}};
  const requests=[];
  const fetch=async(url,opt)=>{ const target=new URL(url,'https://fixture.invalid');requests.push(target);assert.equal(opt.credentials,'same-origin');assert.equal(opt.cache,'no-store');
    const result=await reply(target);return {ok:!result.status,status:result.status||200,json:async()=>result};};
  const code=await readFile(new URL('../source/대시보드/high-complaints-client.js',import.meta.url),'utf8');
  runInNewContext(code,{window,document:{getElementById:by,createElement:()=>new Element()},fetch});
  return {show:window.BIBI_HIGH_COMPLAINTS.show,by,window,requests};
}
const data=url=>url.pathname==='/mdl.json'?{high_rating_complaints:summary}:
  url.pathname==='/fl/s00.json'?{p:{high_rating_complaints:rows.slice(0,2)}}:{q:{high_rating_complaints:rows.slice(2)}};

test('an older index missing a product category uses the full dashboard catalogue',async()=>{
  const older={...summary,catalogue:{...summary.catalogue,p:['상품 P',null,0]}};
  const {show,by,window}=await harness(url=>url.pathname==='/mdl.json'?{high_rating_complaints:older}:data(url));
  window.BASE={prods:[{id:'p',cat:'새우'}]};
  await show({...all,category:'새우'});await flush();
  assert.equal(by('hcTotal').textContent,'불만 리뷰 2건');
  assert.equal(by('hcReviews').children.length,2);
});

test('distinct high-rating reviews, separate reasons, exact filtered originals, upload-only and date range',async()=>{
  const {show,by,requests}=await harness(data);show(all);await flush();
  assert.match(by('hcTotal').textContent,/3건/);
  const reason=k=>by('hcReasons').children.find(n=>n.dataset.reason===k);
  assert.match(reason('price').textContent,/2건/);
  reason('price').onclick();await flush();assert.equal(by('hcReviews').children.length,2);
  assert.match(by('hcReviews').textContent,/<b>작고 조금 비싸요\.<\/b>/);
  by('hcRatings').children.find(n=>n.dataset.stars==='4').onclick();await flush();
  assert.match(by('hcTotal').textContent,/2건/);
  show({...all,source:'upload',category:'새우',product:'p',to:'2026-05-01'});await flush();
  assert.match(by('hcTotal').textContent,/1건/);assert.match(by('hcReviews').textContent,/다 좋지만 가격은 비싸요/);
  assert.ok(requests.every(url=>url.searchParams.get('ai_run')==='baseline'));
});
test('old worker snapshots only use baseline references and identify the fallback; failures are not zero results',async()=>{
  const {show,by,requests}=await harness(url=>url.searchParams.get('ai_run')==='old'?{}:data(url),'old');
  show(all);await flush();assert.match(by('hcCoverage').textContent,/이전/);
  assert.ok(requests.filter(x=>x.pathname.includes('/fl/')).every(x=>x.searchParams.get('ai_run')==='baseline'));
  const invalid=await harness(()=>({status:503}));invalid.show(all);await flush();
  assert.match(invalid.by('hcStatus').textContent,/불러오지 못/);assert.equal(invalid.by('hcTotal').textContent,'');
});
