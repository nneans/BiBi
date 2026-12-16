import test from 'node:test';
import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
import vm from 'node:vm';

const template=await readFile(new URL('../source/소스코드/template.html',import.meta.url),'utf8');
const uploadStart=template.indexOf('const baseEnd=T(BASE.start)');
const uploadEnd=template.indexOf('\ntry{\n  const saved=decodeUploads(await',uploadStart);
assert.ok(uploadStart>=0&&uploadEnd>uploadStart);
const uploadCode=template.slice(uploadStart,uploadEnd);
const header=['상품번호','상품명','구매자평점','리뷰상세내용','리뷰등록일','리뷰글번호','관련리뷰글번호'];
const csv=(id,text='같은 본문',parent='')=>['p1','상품',5,text,'2026-11-11',id,parent];
const date=Date.UTC(2026,10,11), saved={pid:'p1',name:'상품',r:5,txt:'같은 본문',t:date};
const plain=value=>JSON.parse(JSON.stringify(value));

function uploadFixture(rows){
  const state={version:1,rows,files:[]}, posts=[];
  const shared={
    async loadForUpload(){return state},
    async upload(parsed){
      posts.push({summary:plain(parsed.summary),rows:plain([...parsed.rows])});
      return {state:{...state,rows:[...state.rows,...parsed.rows]},summary:parsed.summary};
    },
  };
  const global={BASE:{start:'2025-01-01',ndays:1},DAY:86400000,T:Date.parse,
    catOf:()=>0,ctypes:()=>[],iso:value=>new Date(value).toISOString().slice(0,10),BIBI_SHARED:shared};
  global.window=global;
  vm.runInNewContext(uploadCode,global);
  return {upl:global.UPL,posts};
}

test('CSV checks stored legacy aliases, first occurrence in the file, and distinct follow-up IDs locally',async()=>{
  const {upl,posts}=uploadFixture([['p1|old|body',{...saved,review_id:' 123 '}]]);
  const summary=await upl.add('reviews.csv',header,[csv('123','changed'),csv('124','같은 본문','123'),csv(' 124 ','last')]);
  assert.equal(summary.added,1);assert.equal(summary.dup,2);
  assert.deepEqual(posts[0].rows.map(entry=>entry[0]),['#124']);
  assert.equal(posts[0].rows[0][1].related_review_id,'123');
  assert.equal(posts[0].rows[0][1].txt,'같은 본문');
});

test('an all-duplicate file never starts a shared upload',async()=>{
  const {upl,posts}=uploadFixture([['#123',{...saved,review_id:'123'}]]);
  const summary=await upl.add('repeat.csv',header,[csv('123')]);
  assert.equal(summary.added,0);assert.equal(summary.dup,1);
  assert.equal(posts.length,0);
});

test('backup counts repeated raw keys and ID aliases while retaining the first valid row',async()=>{
  const {upl,posts}=uploadFixture([['p1|legacy|old',{...saved,review_id:'123'}]]);
  const incoming=[
    ['old-key',{...saved,review_id:'123'}],
    ['another-key',{...saved,review_id:'124',txt:'first'}],
    ['#124',{...saved,review_id:'124',txt:'second'}],
    ['#124',{...saved,review_id:'124',txt:'third'}],
  ];
  const summary=await upl.addSaved('backup.json',incoming);
  assert.equal(summary.rows,4);assert.equal(summary.added,1);assert.equal(summary.dup,3);
  assert.deepEqual(posts[0].rows.map(([key,row])=>[key,row.txt]),[['#124','first']]);
});

test('ID-less uploads use their existing composite identity without suppressing a new explicit ID',async()=>{
  const {upl,posts}=uploadFixture([['p1|'+date+'|같은 본문',saved]]);
  const summary=await upl.add('mixed.csv',header,[csv(''),csv('456')]);
  assert.equal(summary.added,1);assert.equal(summary.dup,1);
  assert.deepEqual(posts[0].rows.map(entry=>entry[0]),['#456']);
});

test('Excel formatting cannot change a numeric review key or an explicit text key',()=>{
  const start=template.indexOf('function restoreWorkbookReviewIds');
  const end=template.indexOf('async function handleFile',start);
  assert.ok(start>=0&&end>start);
  const rows=[header, csv('1.23E+10','same','0012')];
  const sheet={'!ref':'B4:H5','4:6':{v:12300000001},'4:7':{v:'0012'}};
  const utils={decode_range:()=>({s:{r:3,c:1}}),encode_cell:({r,c})=>r+':'+c};
  vm.runInNewContext(template.slice(start,end)+'\nrestoreWorkbookReviewIds(sheet,rows,header,utils);',{sheet,rows,header,utils});
  assert.equal(rows[1][5],'12300000001');
  assert.equal(rows[1][6],'0012');
});
