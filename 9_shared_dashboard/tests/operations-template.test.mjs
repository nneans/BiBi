import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import { runInNewContext } from 'node:vm';
import { operationsTemplate } from '../scripts/operations-template.mjs';
import { highComplaintsTemplate } from '../scripts/high-complaints-template.mjs';
import { createHash, webcrypto } from 'node:crypto';

async function weeklyPanel({weeks=[],files=[],rows=[],failed=false,week_events,period,globalDates}) {
  class Element {
    children=[]; value=''; textContent=''; isConnected=true; style={};
    get childElementCount(){return this.children.length;}
    append(...nodes){this.children.push(...nodes);}
    replaceChildren(){this.children=[];this.value='';this.textContent='';}
    add(option){if(!this.children.length)this.value=option.value;this.append(option);}
  }
  const nodes={},events={};
  const dom=id=>nodes[id]??=new Element();
  if(period)dom('opsReportMode').value='period';
  if(globalDates){dom('d1').value=globalDates[0];dom('d2').value=globalDates[1];}
  const classes=new Set();
  let prints=0;
  const window={UPL:{rows:new Map(rows.map((row,i)=>[String(i),row])),files},
    print:()=>prints++,addEventListener:(name,cb)=>events[name]=cb};
  const document={getElementById:dom,createElement:()=>new Element(),body:{classList:{add:k=>classes.add(k),remove:k=>classes.delete(k)}}};
  const fetch=async url=>url.includes('/list?')?{ok:true,json:async()=>({items:[],week_events})}:
    {ok:!failed,json:async()=>({operations:{schema:1,files:[],weeks}})};
  runInNewContext(await readFile(new URL('../source/대시보드/operations-client.js',import.meta.url),'utf8'),{
    window,document,fetch,location:{hash:'#operations'},AbortSignal,URLSearchParams,
    Option:class{constructor(text,value){Object.assign(this,{text,value});}}
  });
  if(period)window.BIBI_PERIOD_REPORT=period;
  events['bibi:boot']();await new Promise(resolve=>setImmediate(resolve));
  const readText=el=>[el.textContent,...el.children.map(readText)].join(' ');
  return {dom,report:()=>readText(dom('opsWeekBody')),sync:(rows)=>{window.UPL.rows=rows;events['bibi:analysis']();},
    print:()=>{dom('opsPrint').onclick();assert.equal(prints,1);
    assert.ok(classes.has('ops-print'));events.afterprint();assert.ok(!classes.size);}};
}

test('legacy uploaded reviews produce a printable dated ratings report even without published upload weeks',async()=>{
  const panel=await weeklyPanel({rows:[{r:2,t:Date.UTC(2026,10,22)},{r:5,t:Date.UTC(2026,10,23)},{r:4,t:Date.UTC(2026,10,24)}]});
  assert.equal(panel.dom('opsPrint').disabled,false);
  assert.equal(panel.dom('opsWeek').children.length,2);
  assert.match(panel.report(),/2026-11-23.*2026-11-29/);
  assert.match(panel.report(),/작성일 기준/);
  assert.match(panel.report(),/2건/);
  assert.match(panel.report(),/5점 1건/);
  assert.doesNotMatch(panel.report(),/불만이 있는 리뷰 0건/);
  panel.print();
});

test('a received upload without a published AI week produces a receipt summary across a Seoul week boundary',async()=>{
  const upload={upload_id:'9c092eca-981a-4379-8919-7f36d94e45ae',upload_at:'2026-11-22T15:30:00Z',name:'테스트.xlsx',added:4,dup:2};
  const panel=await weeklyPanel({files:[upload]});
  assert.equal(panel.dom('opsPrint').disabled,false);
  assert.match(panel.report(),/2026-11-23.*2026-11-29/);
  assert.match(panel.report(),/신규 리뷰 4건/);
  assert.doesNotMatch(panel.report(),/불만이 있는 리뷰 0건/);
  panel.print();
});

test('a delayed shared sync refreshes the weekly report without a new model or an unrelated full regroup',async()=>{
  const panel=await weeklyPanel({});
  const rows=new Map([['#r',{r:5,t:Date.UTC(2026,10,25)}]]);
  panel.sync(rows);
  assert.equal(panel.dom('opsPrint').disabled,false);
  assert.match(panel.report(),/5점 1건/);
  rows.values=()=>{throw Error('unexpected second traversal of the same shared data');};panel.sync(rows);
  assert.match(panel.report(),/5점 1건/);
});

test('legacy ratings remain selectable alongside dated receipts and AI weeks with the same calendar dates',async()=>{
  const start='2026-11-23';
  const panel=await weeklyPanel({weeks:[{start,end:'2026-11-29',reviews:7,complaints:2,topics:[]}],
    files:[{name:'legacy',added:4},{name:'dated',added:3,upload_at:'2026-11-19T15:00:00Z',upload_id:'valid-file'}],
    rows:[{r:5,t:Date.UTC(2026,10,23)},{r:3,t:Date.UTC(2026,10,17)}],
    week_events:{[start]:{confirmed:8,rejected:0,pending:0,applied:0}}});
  assert.match(panel.report(),/불만이 있는 리뷰 2건/);
  const select=panel.dom('opsWeek'), options=select.children;
  assert.equal(options.length,4);
  const matching=options.filter(o=>o.text.startsWith(start));
  assert.equal(new Set(matching.map(o=>o.value)).size,2);
  select.value=matching.find(o=>o.text.includes('작성일')).value;select.onchange();
  assert.match(panel.report(),/작성일 기준/);
  assert.match(panel.report(),/5점 1건/);
  assert.doesNotMatch(panel.report(),/확정 8건/);
  select.value=options.find(o=>o.text.includes('접수 현황')).value;select.onchange();
  assert.match(panel.report(),/신규 리뷰 3건/);
});

test('a review-date report prints without uploads or AI, clamps defaults and respects inclusive user dates',async()=>{
  const queries=[];
  const metrics={bounds:()=>({from:'2025-01-01',to:'2025-12-31'}),summarize:(from,to)=>{
    queries.push([from,to]);const n=from==='2025-03-08'?3:from>'2025-12-31'?0:40;
    return {from,to,reviews:n,low:n?1:0,rating4:n?1:0,rating5:n? n-2:0,average:n?4: null,
      ruleComplaints:n?2:0,ruleReasons:n?[{name:'중량',count:2}]:[],
      products:n?[{id:'a',name:'상품 A',reviews:n,low:1,average:4}]:[]};
  }};
  const panel=await weeklyPanel({period:metrics,globalDates:['2024-12-22','2026-01-01'],failed:true});
  assert.equal(panel.dom('opsPeriodStart').value,'2025-01-01');
  assert.equal(panel.dom('opsPeriodEnd').value,'2025-12-31');
  assert.equal(panel.dom('opsPrint').disabled,false);
  assert.match(panel.report(),/40건/);
  panel.dom('opsPeriodStart').value=panel.dom('opsPeriodEnd').value='2025-03-08';
  panel.dom('opsPeriodEnd').onchange();
  assert.deepEqual(queries.at(-1),['2025-03-08','2025-03-08']);
  assert.match(panel.report(),/3건/);assert.match(panel.report(),/4\.00점/);
  assert.match(panel.report(),/상품 A/);
  assert.match(panel.report(),/표현 규칙.*2건/);assert.match(panel.report(),/중량\s+2건/);
  assert.match(panel.report(),/별점 분포/);assert.match(panel.report(),/저평점 리뷰가 많은 상품/);
  assert.doesNotMatch(panel.report(),/불만이 있는 리뷰 0건/);
  panel.print();
  panel.dom('opsPeriodStart').value='2025-03-09';panel.dom('opsPeriodStart').onchange();
  assert.equal(panel.dom('opsPrint').disabled,true);
  assert.match(panel.report(),/시작일/);
  panel.dom('opsPeriodStart').value=panel.dom('opsPeriodEnd').value='2026-01-12';
  panel.dom('opsPeriodEnd').onchange();assert.equal(panel.dom('opsPrint').disabled,true);
  assert.match(panel.report(),/리뷰가 없습니다/);
  panel.dom('opsReportMode').value='weekly';panel.dom('opsReportMode').onchange();
  assert.match(panel.report(),/분석 결과를 불러오지 못/);
});

test('published AI weeks keep real complaints and printable empty-complaint results; truly empty stays disabled',async()=>{
  const panel=await weeklyPanel({weeks:[{start:'2026-11-23',end:'2026-11-29',reviews:7,complaints:0,topics:[]}]});
  assert.equal(panel.dom('opsPrint').disabled,false);
  assert.match(panel.report(),/불만이 있는 리뷰 0건/);
  panel.print();
  const empty=await weeklyPanel({});
  assert.equal(empty.dom('opsPrint').disabled,true);
  assert.match(empty.report(),/보고서를 만들.*리뷰|출력할.*없/);
  const failed=await weeklyPanel({failed:true});
  assert.match(failed.report(),/불러오지 못/);
});

const oldLines = [
  '</style>', '</div></nav>', '  <section class="view" data-view="upload">',
  '    <p class="note">파일을 올릴 때마다 여기에 쌓입니다.</p>',
  '<script src="/metrics.js"></script>', "  $('#upFiles').innerHTML=U.files.length?one:two;",
  'upPaint();', "const VIEWS=['home','alert','upload'];",
  "function renderScope(){const v=VIEWS.includes('upload');}",
];

test('Claude discrepancies use the published snapshot and original, keep valid reasons, and never pre-dismiss uncertainty', async()=>{
  class Node {
    children=[]; value=''; isConnected=true;
    get childElementCount(){return this.children.length;}
    append(...nodes){this.children.push(...nodes);}
    add(node){this.children.push(node);}
    replaceChildren(...nodes){this.children=nodes;}
    setAttribute(){} scrollIntoView(){}
  }
  const text='포장이 샜어요. 다행히 식품은 차가웠어요.';
  const hash=createHash('sha256').update(text).digest('hex');
  const rows=new Map([['#r1',{pid:'p',review_id:'r1',name:'테스트 상품',r:5,raw_txt:text,txt:text}]]);
  const idx={product_id:'p',review_id:'r1',shard:1,text_hash:hash};
  const event={aspect:'packaging',quote:'포장이 샜어요.',context:[]};
  const data={text_hash:hash,model:['quality','packaging'],verdicts:[
    {...event,decision:'supported',cause:'current_issue'},{aspect:'quality',decision:'rejected',cause:'wrong_aspect',quote:'다행히 식품은 차가웠어요.',context:[]}],findings:[event]};
  const elements={},listeners={},urls=[],posts=[];
  const dom=id=>elements[id]??=new Node();
  const window={UPL:{rows},BIBI_ANALYSIS:{snapshot:'run-a',assetUrl:f=>f+'?ai_run=run-a'},addEventListener:(k,v)=>listeners[k]=v};
  const fetch=async(url,options)=>{
    urls.push(url);
    if(options?.method==='POST')posts.push(JSON.parse(options.body));
    return {ok:true,json:async()=>url.startsWith('mdl.json')?{operations:{schema:1,files:[],weeks:[],post_review:{schema:1,items:[idx]}}}:
      url.includes('fl/s01.json')?{p:{post_review:{r1:data}}}:{items:[]}};
  };
  runInNewContext(await readFile(new URL('../source/대시보드/operations-client.js',import.meta.url),'utf8'),
    {window,document:{getElementById:dom,createElement:()=>new Node()},location:{hash:'#operations'},fetch,
      TextEncoder,crypto:webcrypto,AbortSignal,URLSearchParams,Option:class { constructor(text,value){Object.assign(this,{text,value});}}});
  const find=(node,s)=>node.textContent===s?node:node.children.map(n=>find(n,s)).find(Boolean);
  listeners['bibi:boot']();await new Promise(done=>setImmediate(done));
  const expand=find(dom('opsClaudeList'),'원문과 판정 보기');await expand.onclick();
  assert.ok(urls.some(u=>u.includes('fl/s01.json?ai_run=run-a')));
  await find(dom('opsClaudeList'),'검수 요청 작성').onclick();
  assert.equal(dom('opsDecision').value,'correct');assert.equal(posts.length,0);
  assert.equal(dom('opsReasons').children[0].children[1].value,event.quote);
  data.verdicts[1].decision='uncertain';data.verdicts[1].cause='ambiguous';
  window.BIBI_ANALYSIS.snapshot='run-b'; window.BIBI_ANALYSIS.assetUrl=f=>f+'?ai_run=run-b';
  listeners['bibi:analysis']();await new Promise(done=>setImmediate(done));
  await find(dom('opsClaudeList'),'원문과 판정 보기').onclick();
  await find(dom('opsClaudeList'),'검수 요청 작성').onclick();
  assert.equal(dom('opsDecision').value,'');await dom('opsProposal').onsubmit({preventDefault(){}});assert.equal(posts.length,0);
  data.verdicts[1].decision='rejected';data.verdicts[1].cause='wrong_aspect';
  rows.get('#r1').raw_txt='다른 원문';await expand.onclick();
  await dom('opsProposal').onsubmit({preventDefault(){}});
  assert.equal(posts.length,0);
});

test('the GitHub template gets the new operations UI without copying customer content', () => {
  const result = operationsTemplate(oldLines.join('\r\n'));
  assert.match(result, /id="opsPanel"/);
  assert.match(result, /<script src="\/operations-client\.js"><\/script>/);
  assert.match(result, /업로드 분석·검수함/);
  assert.doesNotMatch(result, /opsKey|검수자 승인키/);
  assert.match(result, /uploadProgress/);
  assert.match(result, /@media print\{body\.ops-print \.util,body\.ops-print #bibiChatOpen,body\.ops-print #bibiChat,/);
  assert.match(result, /bibi:analysis/);
  assert.equal(operationsTemplate(result), result);
  assert.throws(() => operationsTemplate(oldLines.slice(1).join('\n')), /Expected one operations template anchor/);
});

test('both review navigation links retain one decorative icon when upgrading an existing dashboard', async () => {
  const dashboard = await readFile(new URL('../source/대시보드/index.html', import.meta.url), 'utf8');
  const [navigation] = dashboard.match(/<nav class="menu">[\s\S]*?<\/nav>/);
  const icon = /<span class="ic" aria-hidden="true">[^<]+<\/span>/;
  const links = ['operations', 'high-rating-complaints'].map(view => {
    const [link] = navigation.match(new RegExp('<a href="#' + view + '" data-v="' + view + '">[^\\n]*?<\\/a>'));
    assert.match(link, icon);
    return link;
  });
  const existing = navigation + '<section id="opsPanel"><div id="opsClaudeList"></div></section><script src="/high-complaints-client.js"></script>';
  const legacy = links.reduce((html, link) => html.replace(link, link.replace(icon, '')), existing);
  const upgraded = highComplaintsTemplate(operationsTemplate(legacy));
  assert.ok(links.every(link => upgraded.includes(link)));
  assert.equal(highComplaintsTemplate(operationsTemplate(upgraded)), upgraded);
});

test('rendering an existing operations panel removes only the previous approval field', () => {
  const keyless = operationsTemplate(oldLines.join('\n'));
  const anchor = '목록 새로고침</button>';
  const prior = keyless.replace(anchor, anchor + '<label>검수자 승인키 <input type="password" id="opsKey" autocomplete="off"></label>');
  assert.notEqual(prior, keyless);
  assert.equal(operationsTemplate(prior), keyless);
  assert.equal(operationsTemplate(operationsTemplate(prior)), keyless);
});

test('review actions send ordinary authenticated requests with no separate approval key', async () => {
  class Element {
    children = [];
    value = '';
    isConnected = true;
    get childElementCount() { return this.children.length; }
    append(...nodes) { this.children.push(...nodes); }
    replaceChildren() { this.children = []; }
  }
  const html = operationsTemplate(oldLines.join('\n'));
  const elements = Object.fromEntries([...html.matchAll(/id="([^"]+)"/g)].map(([, id]) => [id, new Element()]));
  elements.opsState.value = 'pending';
  const listeners = {};
  const decisions = [];
  const item = { id:'synthetic-review', review_key:'#test', review_id:'test', product_id:'demo',
    decision:'dismiss', evidence:[] };
  const fetch = async (url, options) => {
    if (url.endsWith('/decide')) decisions.push(options);
    const body = url.includes('/list?') ? { items:[item] } : {};
    return { ok:true, json:async () => body };
  };
  const source = await readFile(new URL('../source/대시보드/operations-client.js', import.meta.url), 'utf8');
  runInNewContext(source, {
    window:{addEventListener:(event, callback) => { listeners[event]=callback; }},
    document:{getElementById:id => elements[id], createElement:() => new Element()},
    location:{hash:'#operations'}, fetch, AbortSignal, URLSearchParams,
  });
  listeners['bibi:boot']();
  await new Promise(resolve => setImmediate(resolve));
  for (const [caption, approved] of [['확정 후 재분류', true], ['반려', false]]) {
    const control = elements.opsQueue.children[0].children.find(node => node.textContent === caption);
    assert.ok(control);
    await control.onclick({currentTarget:control});
    const request = decisions.at(-1);
    assert.equal(request.credentials, 'same-origin');
    assert.deepEqual(Object.keys(request.headers), ['content-type']);
    assert.deepEqual(JSON.parse(request.body), {id:item.id, approved});
    assert.match(elements.opsMsg.textContent, approved ? /다음 모델 학습자료에 저장됐습니다/ : /요청을 반려했습니다/);
  }
  assert.equal(decisions.length, 2);
});

test('review reason labels use the same 13 AI display labels and each quantity choice keeps its parent', async () => {
  class Element {
    children = [];
    value = '';
    isConnected = true;
    get childElementCount() { return this.children.length; }
    append(...nodes) { this.children.push(...nodes); }
    add(node) { this.append(node); }
    replaceChildren() { this.children = []; }
    setAttribute() {}
  }
  const html = operationsTemplate(oldLines.join('\n'));
  const elements = Object.fromEntries([...html.matchAll(/id="([^"]+)"/g)].map(([, id]) => [id, new Element()]));
  const listeners = {}, proposed = [];
  const row = {name:'테스트 새우',r:4,raw_txt:'900g만 들어 있었어요.',txt:'900g만 들어 있었어요.',review_id:'r1'};
  const props = {
    window:{UPL:{rows:new Map([['#r1',row]])},addEventListener:(event,fn) => {listeners[event]=fn;}},
    document:{getElementById:id => (elements[id] ??= new Element()),createElement:() => new Element()},
    location:{hash:'#operations'}, AbortSignal,URLSearchParams, crypto:{randomUUID:()=> 'fixture'},
    Option:class {constructor(text,value){this.text=text;this.value=value;}},
    fetch:async (url,options) => {
      if (url.endsWith('/submit')) proposed.push(JSON.parse(options.body));
      return {ok:true,json:async()=>({items:[]})};
    },
  };
  for (const file of ['keyword-client.js','operations-client.js']) {
    runInNewContext(await readFile(new URL('../source/대시보드/'+file, import.meta.url),'utf8'), props);
  }
  props.window.BIBI_ASPECTS.setLabels([['texture','테스트용 동일 표시명'],['quantity','이전 이름']]);
  listeners['bibi:boot']();
  await new Promise(resolve => setImmediate(resolve));
  elements.opsQuery.value = '새우';
  elements.opsFind.onsubmit({preventDefault(){}});
  elements.opsMatches.children[0].onclick();
  elements.opsDecision.value = 'correct';
  elements.opsDecision.onchange({target:elements.opsDecision});
  const [select,quote] = elements.opsReasons.children[0].children;
  const parent = select.children.filter(option => !option.value.includes(':'));
  assert.equal(parent.length,13);
  for (const option of parent) {
    const label = props.window.BIBI_ASPECTS.label(option.value);
    assert.equal(option.text, option.value === 'quantity' ? label+' (세부 구분 없음)' : label);
  }
  assert.deepEqual(select.children.filter(x=>x.value.includes(':')).map(x=>[x.value,x.text]),
    [['quantity:size','크기'],['quantity:weight','중량'],['quantity:count','수량']]);
  select.value='quantity:weight';select.onchange();quote.value=row.raw_txt;quote.oninput();
  await elements.opsProposal.onsubmit({preventDefault(){}});
  assert.deepEqual(proposed[0].evidence,[{aspect:'quantity',quote:row.raw_txt,subreason:'weight'}]);
});
