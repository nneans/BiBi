import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import { test } from 'node:test';
import { runInNewContext } from 'node:vm';
import { keywordTemplate } from '../scripts/keyword-template.mjs';

const source = new URL('../source/대시보드/keyword-client.js', import.meta.url);
const template = new URL('../source/소스코드/template.html', import.meta.url);
const flush = () => new Promise(resolve => setImmediate(resolve));

class Element {
  children = [];
  hidden = false;
  disabled = false;
  classList = { toggle() {} };
  attributes = {};
  style = { setProperty() {} };
  dataset = {};
  text = '';
  constructor(tag = '') { this.tag = tag; }
  set textContent(value) { this.text = String(value); this.children = []; }
  get textContent() { return this.text + this.children.map(node => node.textContent).join(''); }
  append(...nodes) { this.children.push(...nodes); }
  replaceChildren(...nodes) { this.text = ''; this.children = nodes; }
  setAttribute(name, value) { this.attributes[name] = value; }
  closest() { return this; }
}

async function harness(reply) {
  const elements = Object.fromEntries(['kwList', 'kwListTitle', 'kwReviewCount', 'kwRating', 'kwRange', 'kwRankStatus', 'kwRankRetry',
    'kwMore', 'kwEv', 'kwEvT', 'kwEvN', 'kwEvL', 'kwEvX', 'kwView', 'kwTop'].map(id => [id, new Element()]));
  for (const rating of ['all','1','2','3','4','5']) {
    const button = new Element('button');
    button.dataset.v = rating;
    elements.kwRating.append(button);
  }
  const requests = [];
  const fetch = async (url, options) => {
    assert.equal(options.credentials, 'same-origin');
    assert.equal(options.cache, 'no-store');
    const target = new URL(url, 'https://test.invalid');
    requests.push(target);
    const response = await reply(target);
    return { ok:!response.status, status:response.status ?? 200, json:async () => response };
  };
  const window = {};
  runInNewContext(await readFile(source, 'utf8'), {
    window, document:{
      getElementById:id => elements[id],
      createElement:tag => new Element(tag),
      createTextNode:text => { const node = new Element('#text'); node.textContent = text; return node; },
    }, fetch, URLSearchParams, AbortController,
  });
  return { window, elements, requests };
}

const ranking = { rows:[{id:'size',label:'크기',reviews:2}], review_count:17, revision:'fixture-42' };
const scope = { from:'2026-11',to:'2026-11',category:'새우',product:'10',source:'upload',epoch:1 };

const chooseRating = (elements, value) => elements.kwRating.onclick({
  target:elements.kwRating.children.find(button => button.dataset.v === value),
});

test('all ratings are the default, each star retains shared filters and 4-star originals use the same revision', async () => {
  const raw = '<strong>크기가 작아요</strong>';
  const { window, elements, requests } = await harness(url => {
    if (url.pathname.endsWith('/rank')) return ranking;
    const page = url.searchParams.has('cursor') ? 2 : 1;
    return { rows:[{id:String(page),product_id:'10',product_name:'새우',date:'2026-11-14',
      rating:4,text:raw,matches:[{start:8,end:10}]}], revision:ranking.revision,total:2,next_cursor:page===1?'second':null };
  });
  window.BIBI_KEYWORDS.setScope(scope);
  await flush();
  assert.match(elements.kwListTitle.textContent, /전체 별점/);
  assert.match(elements.kwReviewCount.textContent, /17건/);
  assert.match(elements.kwList.textContent, /크기/);
  for (const star of ['1','2','3','4','5','all','4']) {
    chooseRating(elements,star);
    await flush();
    assert.equal(requests.at(-1).searchParams.get('rating'),star === 'all' ? null : star);
  }
  assert.match(elements.kwListTitle.textContent, /4점/);
  elements.kwList.children.find(node => node.tag === 'button').onclick();
  await flush();
  assert.match(elements.kwEvT.textContent, /4점/);
  assert.match(elements.kwEvL.textContent, /<strong>크기가 작아요<\/strong>/);
  assert.equal(elements.kwMore.hidden, false);
  elements.kwMore.onclick();
  await flush();
  assert.equal(elements.kwEvL.children.length, 2);
  assert.equal(elements.kwMore.hidden, true);
  for (const url of requests) {
    assert.match(url.pathname,/^\/api\/keywords\/ratings\/(rank|reviews)$/);
    assert.equal(url.searchParams.has('side'),false);
    for (const key of ['from','to','category','product','source']) assert.equal(url.searchParams.get(key),scope[key]);
  }
  assert.equal(requests[0].searchParams.get('rating'),null);
  assert.deepEqual(requests.slice(-2).map(url => url.searchParams.get('rating')), ['4','4']);
  assert.deepEqual(requests.slice(-2).map(url => url.searchParams.get('revision')), [ranking.revision,ranking.revision]);
  assert.deepEqual(requests.slice(-2).map(url => url.searchParams.get('cursor')), [null,'second']);
});

test('changing stars closes originals, rejects stale star ranking, and compares only the selected star',async () => {
  let finish;
  const slow = new Promise(resolve => { finish = resolve; });
  const {window,elements,requests} = await harness(url => {
    if (url.pathname.endsWith('/reviews')) return {revision:ranking.revision,rows:[],total:2,next_cursor:null};
    return url.searchParams.get('rating') === '3' ? slow : ranking;
  });
  window.BIBI_KEYWORDS.setScope({...scope,previousFrom:'2026-10',previousTo:'2026-10'});
  await flush();
  elements.kwList.children.find(node => node.tag === 'button').onclick();
  await flush();
  chooseRating(elements,'3');
  assert.equal(elements.kwEv.hidden,true);
  chooseRating(elements,'4');
  await flush();
  finish({rows:[{id:'wrong',label:'이전 조회',reviews:1}],review_count:3,revision:'old'});
  await flush();
  assert.doesNotMatch(elements.kwList.textContent,/이전 조회/);
  const comparison = requests.at(-1);
  assert.equal(comparison.searchParams.get('rating'),'4');
  assert.equal(comparison.searchParams.get('from'),'2026-10');
  assert.equal(comparison.searchParams.get('to'),'2026-10');
});

test('empty keyword matches can still have reviews in the selected cohort',async () => {
  const {window,elements} = await harness(()=>({rows:[],review_count:19,revision:'r'}));
  window.BIBI_KEYWORDS.setScope(scope);
  await flush();
  assert.match(elements.kwReviewCount.textContent,/19건/);
  assert.match(elements.kwList.textContent,/키워드가 없습니다/);
  assert.equal(elements.kwRankRetry.hidden,true);
});

test('changing filters prevents a stale response and unavailable data is not an empty ranking', async () => {
  let finish;
  const slow = new Promise(resolve => { finish = resolve; });
  const { window, elements } = await harness(url => url.searchParams.get('category')==='새우' ? slow : {status:503});
  window.BIBI_KEYWORDS.setScope(scope);
  window.BIBI_KEYWORDS.setScope({...scope,category:'어패류'});
  await flush();
  finish(ranking);
  await flush();
  assert.match(elements.kwRankStatus.textContent, /불러오지 못했습니다/);
  assert.equal(elements.kwRankRetry.hidden, false);
  assert.equal(elements.kwList.children.length, 0);
  assert.equal(elements.kwEv.hidden, true);
});

test('template overlay is idempotent and compiles its updated app code', async () => {
  const html = keywordTemplate(await readFile(template, 'utf8'));
  assert.equal(keywordTemplate(html) === html,true);
  assert.equal(html.includes('src="/keyword-client.js"'),true);
  assert.equal(html.includes('id="kwMore"'),true);
  assert.equal(html.includes('id="kwRating"'),true);
  assert.equal(html.includes('긍정: ${KWTOP.p'),false);
  assert.equal(html.includes('5점 리뷰에 가장 많이 나온 말은'),false);
  assert.equal(html.includes('크기·중량·수량'),true);
  assert.equal(html.includes('function renderKwEv()'),false);
  assert.doesNotThrow(() => new Function('DATA',html.match(/<script id="appcode" type="text\/plain">([\s\S]*?)<\/script>/)[1]));
});
