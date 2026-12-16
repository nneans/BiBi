import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
import test from 'node:test';
import {runInNewContext} from 'node:vm';

const dashboardClient = await readFile(new URL('../source/대시보드/operations-client.js', import.meta.url), 'utf8');
const data = {
  start:'2025-01-01', ndays:4, cats:['갑각류','어류'], types:['배송','가격'],
  catDaily:{
    '갑각류':{n:[2,0,0,1],low:[1,0,0,0],r4:[1,0,0,0],sum:[6,0,0,5],comp:[1,0,0,0],t0:[1,0,0,0],t1:[1,0,0,0]},
    '어류':{n:[0,1,0,1],low:[0,0,0,0],r4:[0,0,0,1],sum:[0,5,0,4],comp:[0,1,0,0],t0:[0,1,0,0],t1:[0,0,0,0]},
  },
  prods:[
    {id:'p1',name:'새우',d:[0,3],n:[2,1],low:[1,0],sum:[6,5]},
    {id:'p2',name:'명태',d:[1,3],n:[1,1],low:[0,0],sum:[5,4]},
  ],
};
function setup() {
  let builds=0;
  const uploads={mode:'only',rows:new Map(),files:[],build(mode){assert.equal(mode,'cum');builds++;return data;}};
  const window={UPL:uploads,addEventListener(){}};
  runInNewContext(dashboardClient,{window});
  return {window,uploads,builds:()=>builds};
}
test('period reports use cumulative published dashboard rating data even without uploads or a weekly model',()=>{
  const {window,uploads,builds}=setup(), api=window.BIBI_PERIOD_REPORT;
  assert.equal(api.bounds().from,'2025-01-01');
  assert.equal(api.bounds().to,'2025-01-04');
  const daily=api.summarize('2025-01-01','2025-01-01');
  assert.deepEqual([daily.reviews,daily.low,daily.rating4,daily.rating5,daily.average],[2,1,1,0,3]);
  assert.equal(daily.products[0].name,'새우');
  const all=api.summarize('2024-01-01','2026-01-01');
  assert.deepEqual([all.reviews,all.low,all.rating4,all.rating5,all.average],[5,1,2,2,4]);
  assert.equal(all.products.map(p=>p.id).join(','),'p1,p2');
  assert.equal(all.products[0].average,11/3);
  assert.equal(all.ruleComplaints,2);
  assert.equal(all.ruleReasons.map(r=>r.name+' '+r.count).join(','),'배송 2,가격 1');
  assert.equal(all.ratings,undefined);
  assert.equal(builds(),1);
  uploads.rows=new Map(); uploads.storageError='공유 데이터 로드 실패';
  assert.equal(api.summarize('2025-01-02','2025-01-02').storageError,uploads.storageError);
  assert.equal(builds(),2);
});
test('period report bounds include both endpoints and reject malformed or reversed dates',()=>{
  const {window}=setup(), api=window.BIBI_PERIOD_REPORT;
  const end=api.summarize('2025-01-04','2025-01-04');
  assert.equal(end.reviews,2);
  for(const dates of [['2025-01-03','2025-01-03'],['2024-01-01','2024-01-01'],['2026-01-01','2026-01-01']]){
    const empty=api.summarize(...dates);
    assert.equal(empty.reviews,0);assert.equal(empty.average,null);assert.equal(empty.products.length,0);
  }
  for(const dates of [['2025-01-02','2025-01-01'],['2025-02-30','2025-03-03'],['','2025-01-01']]){
    assert.throws(()=>api.summarize(...dates));
  }
  delete window.UPL; assert.equal(api.bounds(),null);
});

test('trend totals and eligible comparisons use the actual inclusive calendar windows',()=>{
  const api=setup().window.BIBI_PERIOD_REPORT;
  const all=api.summarize('2025-01-01','2025-01-04');
  assert.equal(all.comparison,null);
  assert.equal(all.trend.unit,'일');
  assert.deepEqual(Array.from(all.trend.bins,b=>b.reviews),[2,1,0,2]);
  assert.equal(all.trend.bins[2].lowRate,null);
  assert.equal(all.trend.bins.reduce((n,b)=>n+b.low,0),all.low);
  const second=api.summarize('2025-01-03','2025-01-04');
  assert.deepEqual([second.comparison.from,second.comparison.to,second.comparison.reviews,second.comparison.low],['2025-01-01','2025-01-02',3,1]);
  assert.equal(api.summarize('2025-01-04','2025-01-04').comparison.average,null);
  assert.equal(api.summarize('2025-01-04','2025-01-06').comparison,null);
  assert.equal(api.summarize('2025-01-04','2025-01-06').coverage.to,'2025-01-04');
});
