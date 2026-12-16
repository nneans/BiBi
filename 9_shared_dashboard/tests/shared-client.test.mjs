import test from 'node:test';
import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
import vm from 'node:vm';

const source=await readFile(new URL('../source/대시보드/shared-client.js',import.meta.url),'utf8');
const analysisSource=await readFile(new URL('../source/대시보드/analysis-client.js',import.meta.url),'utf8');
const makeRow=(key,txt=key)=>[key,{pid:'test',name:'Test product',txt,t:1792022400000,r:5}];
const file=name=>({name,rows:1,added:1,dup:0,bad:0,hidden:0,after:1});
const page=(revision,history_revision,count,fields={})=>({revision,history_revision,count,generation:0,delta_version:1,
  rows:[],files:null,next_cursor:null,...fields});
const response=(body,status=200)=>Response.json(body,{status});
const marker='a'.repeat(64);
const plain=value=>JSON.parse(JSON.stringify(value));

function client(serve){
  const calls=[];
  const upl={busy:false,applied:null,refreshes:0,async refresh(){this.refreshes++;this.applied=await window.BIBI_SHARED.load()}};
  const window={UPL:upl,addEventListener(){}};
  const context={window,UPL:upl,document:{hidden:false,querySelector:()=>null},URLSearchParams,AbortSignal,TextEncoder,crypto,
    setInterval(){},fetch:async(path,options)=>{
      const url=new URL(path,'https://test.example');calls.push(url);
      return serve(url,options,calls);
    }};
  vm.runInNewContext(source,context);
  return {shared:window.BIBI_SHARED,calls,upl};
}

test('full and incremental pages use pinned cursors and merge added or enriched reviews',async()=>{
  const old=file('old.csv'),newer=file('new.csv');
  const {shared,calls}=client(url=>{
    const params=url.searchParams,cursor=params.get('cursor');
    if(url.pathname.endsWith('/page')){
      if(!cursor)return response(page(2,3,2,{rows:[makeRow('a')],files:[old],next_cursor:marker}));
      assert.equal(params.get('revision'),'2');assert.equal(cursor,marker);
      return response(page(2,3,2,{rows:[makeRow('b')],files:[]}));
    }
    assert.ok(url.pathname.endsWith('/changes'));assert.equal(params.get('since'),'2');
    assert.equal(params.get('history_since'),'3');assert.equal(params.get('generation'),'0');
    if(!cursor)return response(page(4,4,4,{rows:[makeRow('a','enriched'),makeRow('c')],files:[old,newer],next_cursor:'3:'+marker}));
    assert.equal(params.get('revision'),'4');assert.equal(params.get('history_revision'),'4');assert.equal(cursor,'3:'+marker);
    return response(page(4,4,4,{rows:[makeRow('d')]}));
  });
  assert.deepEqual(plain(await shared.load()),{version:1,rows:[makeRow('a'),makeRow('b')],files:[old]});
  assert.deepEqual(plain(await shared.load()),{version:1,rows:[makeRow('a','enriched'),makeRow('b'),makeRow('c'),makeRow('d')],files:[old,newer]});
  assert.equal(calls.filter(u=>u.pathname.endsWith('/page')).length,2);
});

test('polling applies a history-only revision without downloading reviews again',async()=>{
  const old=file('initial.csv'),duplicate={...file('duplicate.csv'),added:0,dup:1,after:0};
  const {shared,calls,upl}=client(url=>{
    if(url.pathname.endsWith('/page'))return response(page(1,1,1,{rows:[makeRow('a')],files:[old]}));
    if(url.pathname.endsWith('/status'))return response(page(1,2,1));
    assert.equal(url.searchParams.get('since'),'1');assert.equal(url.searchParams.get('history_since'),'1');
    return response(page(1,2,1,{files:[old,duplicate]}));
  });
  await shared.load();
  await shared.refreshIfChanged();await shared.refreshIfChanged();
  assert.equal(upl.refreshes,1);
  assert.deepEqual(plain(upl.applied),{version:1,rows:[makeRow('a')],files:[old,duplicate]});
  assert.equal(calls.filter(u=>u.pathname.endsWith('/page')).length,1);
});

test('failed and conflicted partial reads never advance the bookmark on retry',async()=>{
  let phase=0;
  const {shared}=client(url=>{
    const cursor=url.searchParams.get('cursor');
    if(url.pathname.endsWith('/page'))return response(page(1,1,1,{rows:[makeRow('a')],files:[]}));
    assert.equal(url.searchParams.get('since'),'1');
    if(!cursor){
      if(phase<2)return response(page(2,2,2,{rows:[makeRow(phase===0?'b':'wrong-attempt')],files:[],next_cursor:'2:'+marker}));
      return response(page(3,3,3,{rows:[makeRow('b'),makeRow('c')],files:[]}));
    }
    if(phase++===0)return response({error:'Temporary failure'},503);
    return response({error:'Version moved',code:'40001'},409);
  });
  await shared.load();
  await assert.rejects(shared.load(),/Temporary failure/);
  const saved=await shared.load();
  assert.deepEqual(plain(saved.rows),[makeRow('a'),makeRow('b'),makeRow('c')]);
});

test('generation reset and old server errors recover with complete full snapshots',async()=>{
  let mode='initial';
  const {shared}=client(url=>{
    if(url.pathname.endsWith('/changes')){
      if(mode==='clear')return response(page(3,3,0,{generation:1,reset:true}));
      if(mode==='legacy')return response({error:'Unknown endpoint'},404);
      throw Error('unexpected delta');
    }
    if(mode==='initial')return response(page(2,2,1,{rows:[makeRow('old')],files:[file('before.csv')]}));
    if(mode==='clear')return response(page(3,3,0,{generation:1,files:[]}));
    return response({revision:3,rows:[makeRow('from legacy')],files:[],next_cursor:null});
  });
  await shared.load();
  mode='clear';assert.deepEqual(plain(await shared.load()),{version:1,rows:[],files:[]});
  mode='legacy';assert.deepEqual(plain((await shared.load()).rows),[makeRow('from legacy')]);
  assert.deepEqual(plain((await shared.load()).rows),[makeRow('from legacy')]);
});

test('a published baseline membership index change refreshes old rows even without a new review revision',async()=>{
  const firstIndex='a'.repeat(64),secondIndex='b'.repeat(64);
  let index=firstIndex;
  const {shared,upl,calls}=client(url=>{
    if(url.pathname.endsWith('/status'))return response(page(2,2,1,{baseline_index:index}));
    if(url.pathname.endsWith('/changes'))return response(page(2,2,1,{baseline_index:index}));
    const row=makeRow('a');row[1].baseline_member=index===firstIndex;
    return response(page(2,2,1,{rows:[row],files:[],baseline_index:index}));
  });
  const before=await shared.load();
  assert.equal(before.baseline_index,firstIndex);
  assert.equal(before.rows[0][1].baseline_member,true);
  index=secondIndex;
  await shared.refreshIfChanged();
  assert.equal(upl.applied.baseline_index,secondIndex);
  assert.equal(upl.applied.rows[0][1].baseline_member,false);
  assert.equal(calls.filter(url=>url.pathname.endsWith('/page')).length,2);
});

test('checking keys for a new upload reuses a current local snapshot and refreshes a newer one',async()=>{
  let rev=1;
  const {shared,calls}=client(url=>{
    if(url.pathname.endsWith('/status'))return response({revision:rev,count:rev});
    assert.ok(url.pathname.endsWith('/page'));
    return response({revision:rev,count:rev,rows:rev===1?[makeRow('#1')]:[makeRow('#1'),makeRow('#2')],files:[]});
  });
  await shared.load();
  assert.equal((await shared.loadForUpload()).rows.length,1);
  assert.equal(calls.filter(url=>url.pathname.endsWith('/page')).length,1);
  rev=2;
  assert.equal((await shared.loadForUpload()).rows.length,2);
  assert.equal(calls.filter(url=>url.pathname.endsWith('/page')).length,2);
});

test('new immutable upload receipts are validated without excluding older uploads',async()=>{
  const old=file('old.csv'),current={...file('same-name.csv'),upload_id:'ed043261-fb93-456a-a2f5-429c0d108f0b',
    upload_at:'2026-11-20T15:00:00.123456+00:00',analysis_revision:2};
  const {shared}=client(()=>response(page(2,2,0,{files:[old,current]})));
  const history=await shared.load();
  assert.deepEqual(plain(history.files),[old,current]);
  assert.equal(shared.uploadReceipt(history.files[0]),null);
  assert.deepEqual(plain(shared.uploadReceipt(history.files[1])),
    {id:current.upload_id,date:current.upload_at,revision:2});
  assert.equal(shared.uploadReceipt({...current,analysis_revision:'2'}),null);
  assert.equal(shared.uploadReceipt({...current,upload_at:'yesterday'}),null);
});

test('upload progress uses exact revisions, first publication times, and legacy fallback',async()=>{
  const a={...file('same-name.csv'),upload_id:'ed043261-fb93-456a-a2f5-429c0d108f0b',
    upload_at:'2026-11-20T15:00:00+00:00',analysis_revision:2};
  const b={...a,upload_id:'50626620-feae-4ba0-af8c-0782987c89c9',analysis_revision:3};
  const {shared}=client(()=>{throw Error('Unexpected review fetch');});
  let status={state:'running',revision:3,running_revision:2,processed_revision:1};
  const events=[];
  const context={BIBI_SHARED:shared,document:{hidden:false,getElementById:()=>null},
    fetch:async()=>response(status),AbortSignal,Event,setInterval(){},addEventListener(){},
    dispatchEvent(event){events.push(event.type);}};
  context.window=context;
  vm.runInNewContext(analysisSource,context);
  const panel=context.BIBI_ANALYSIS;
  await panel.ready;
  assert.equal(panel.uploadProgress(a).kind,'processing');
  assert.equal(panel.uploadProgress(b).kind,'pending');
  status={state:'waiting',revision:3,processed_revision:1,claude_waiting_revision:2};
  await panel.refresh();
  assert.equal(panel.uploadProgress(a).kind,'waiting_claude');
  assert.equal(panel.uploadProgress(b).kind,'pending');
  status={state:'complete',revision:3,processed_revision:3,
    upload_published:{[a.upload_id]:'2026-11-21T01:00:00+00:00'}};
  await panel.refresh();
  assert.equal(panel.uploadProgress(a).kind,'published');
  assert.notEqual(panel.uploadProgress(a).published,'');
  assert.equal(panel.uploadProgress(b).published,'');
  assert.equal(panel.uploadProgress(file('legacy.csv')).kind,'unknown');
  assert.equal(panel.uploadProgress({...b,added:0,analysis_revision:null}).kind,'not_needed');
  assert.equal(panel.uploadProgress({...b,analysis_revision:4}).kind,'validated');
  assert.ok(events.filter(name=>name==='bibi:analysis').length>=3);
});
