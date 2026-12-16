(() => {
  'use strict';
  const by = id => document.getElementById(id);
  const fmt = n => n.toLocaleString('ko-KR');
  const subtypeLabels = {'quantity.size':'크기','quantity.weight':'중량','quantity.count':'수량'};
  const reasonLabel = key => subtypeLabels[key] || window.BIBI_ASPECTS?.label(key) || key;
  const pageSize = 20;
  const element = (tag,text,css) => {
    const node = document.createElement(tag);
    if (text !== undefined) node.textContent = text;
    if (css) node.className = css;
    return node;
  };
  const isStars = value => value===4 || value===5;
  const isStrings = list => Array.isArray(list) && list.every(v=>typeof v==='string' && v.length>0);
  let scope, scopeKey, index, generation=0, pageGeneration=0, stars='all', reason='all', visible=[], shown=0;
  let prepared, preparedFor;

  async function asset(file,run) {
    const res = await fetch('/'+file+'?ai_run='+encodeURIComponent(run),{credentials:'same-origin',cache:'no-store'});
    if (!res.ok) throw new Error('HTTP '+res.status);
    return res.json();
  }
  async function loadIndex(requested) {
    let run=requested;
    let mdl=await asset('mdl.json',run);
    if (run!=='baseline' && !Object.hasOwn(mdl,'high_rating_complaints')) {
      run='baseline';
      mdl=await asset('mdl.json',run);
    }
    const meta=mdl.high_rating_complaints;
    if (meta?.schema!==1 || !meta.products || !meta.catalogue || !Number.isSafeInteger(meta.analyzed)) throw new Error('index');
    const rows=[], ids=new Set();
    const categories=new Map((window.BASE?.prods||[]).map(p=>[String(p.id),p.cat]));
    for (const [pid,entries] of Object.entries(meta.products)) {
      const info=Object.hasOwn(meta.catalogue,pid) && meta.catalogue[pid];
      if (!Array.isArray(info) || typeof info[0]!=='string' || (info[1]!=null && typeof info[1]!=='string') ||
          !Number.isInteger(info[2]) || info[2]<0 || info[2]>9999 || !Array.isArray(entries)) throw new Error('catalogue');
      const category=info[1] || categories.get(pid) || '기타';
      for (const entry of entries) {
        const [id,date,rating,reasons,subtypes,uploaded]=entry;
        if (typeof id!=='string' || !id || ids.has(id) || !/^\d{4}-\d{2}-\d{2}$/.test(date) || !isStars(rating) ||
            !isStrings(reasons) || !reasons.length || !isStrings(subtypes) || typeof uploaded!=='boolean') throw new Error('review index');
        ids.add(id);
        const keys=new Set(reasons);
        for (const subtype of subtypes) {
          const key='quantity.'+subtype;
          if (!keys.has('quantity') || !Object.hasOwn(subtypeLabels,key)) throw new Error('quantity evidence');
          keys.add(key);
        }
        rows.push({id,pid,date,rating,keys,uploaded,name:info[0],category,shard:info[2]});
      }
    }
    rows.sort((a,b)=>b.date.localeCompare(a.date) || b.id.localeCompare(a.id));
    return {rows,meta,run,fallback:requested!==run,shards:new Map()};
  }
  function getIndex(run) {
    if (prepared && preparedFor===run) return prepared;
    preparedFor=run;
    const task=loadIndex(run).catch(e=>{if(prepared===task)prepared=null;throw e;});
    prepared=task;
    return task;
  }
  function loadShard(data,number) {
    if (data.shards.has(number)) return data.shards.get(number);
    const task=asset('fl/s'+String(number).padStart(2,'0')+'.json',data.run).then(file=>{
      const result=new Map();
      for (const [pid,product] of Object.entries(file)) {
        if (!product.high_rating_complaints) continue;
        for (const row of product.high_rating_complaints) {
          if (row.pid!==pid || typeof row.id!=='string' || result.has(row.id)) throw new Error('original review');
          result.set(row.id,row);
        }
      }
      return result;
    }).catch(e=>{data.shards.delete(number);throw e;});
    data.shards.set(number,task);
    return task;
  }
  function evidenceFor(row,key) {
    const sub=Object.hasOwn(subtypeLabels,key);
    const values=sub?row.subreasons?.[key.slice('quantity.'.length)]:row.reasons?.[key];
    if (!isStrings(values) || !values.length) throw new Error('evidence');
    return [...new Set(values)];
  }
  function reviewCard(entry,row,selected) {
    if (!row || row.pid!==entry.pid || row.rating!==entry.rating || row.date!==entry.date || typeof row.text!=='string' || !row.text)
      throw new Error('review data');
    const card=element('article',undefined,'rv');
    const meta=element('div',undefined,'meta');
    meta.append(element('b',entry.name),element('time',entry.date,'num'),element('span',entry.rating+'점','stars'));
    card.append(meta,element('p',row.text,'hc-original'));
    const keys=selected==='all'?[...entry.keys].filter(key=>!Object.hasOwn(subtypeLabels,key)):[selected];
    for (const key of keys) {
      let label=reasonLabel(key);
      if (key==='quantity') {
        const subs=[...entry.keys].filter(k=>Object.hasOwn(subtypeLabels,k)).map(reasonLabel);
        if(subs.length)label+=' ('+subs.join('·')+')';
      }
      const evidence=element('div',undefined,'hc-evidence');
      evidence.append(element('strong',label+' 판정 문장'));
      for (const quote of evidenceFor(row,key)) evidence.append(element('blockquote',quote));
      card.append(evidence);
    }
    return card;
  }
  async function nextPage() {
    if (!index || shown>=visible.length) return;
    const version=++pageGeneration,data=index,page=visible.slice(shown,shown+pageSize),selected=reason;
    const more=by('hcMore'), status=by('hcListStatus');
    more.hidden=true;
    status.textContent='리뷰 원문을 불러오는 중…';
    try {
      const cards=await Promise.all(page.map(async entry=>{
        const originals=await loadShard(data,entry.shard);
        return reviewCard(entry,originals.get(entry.id),selected);
      }));
      if(version!==pageGeneration) return;
      by('hcReviews').append(...cards);
      shown+=cards.length;
      status.textContent=fmt(visible.length)+'건 중 '+fmt(shown)+'건 표시 · 최신순';
      more.hidden=shown>=visible.length;
      more.textContent='원문 더 보기';
    } catch (_) {
      if(version!==pageGeneration) return;
      status.textContent='리뷰 원문을 불러오지 못했습니다.';
      more.textContent='원문 다시 불러오기';
      more.hidden=false;
    }
  }
  function showReason(filtered,selected) {
    reason=selected;
    const buttons=by('hcReasons').children;
    for (const button of buttons) {
      const on=button.dataset.reason===selected;
      button.classList.toggle('on',on);
      button.setAttribute('aria-pressed',String(on));
    }
    visible=selected==='all'?filtered:filtered.filter(row=>row.keys.has(selected));
    shown=0;pageGeneration++;
    by('hcReviews').replaceChildren();
    by('hcMore').hidden=true;
    by('hcListTitle').textContent=(selected==='all'?'전체 불만':reasonLabel(selected))+' 리뷰 원문';
    by('hcListStatus').textContent=visible.length?'':'선택한 조건에 해당하는 AI 불만 리뷰가 없습니다.';
    if(visible.length) nextPage();
  }
  function render() {
    const filtered=index.rows.filter(row=>row.date>=scope.from && row.date<=scope.to &&
      (!scope.product || row.pid===scope.product) && (!scope.category || row.category===scope.category) &&
      (scope.source!=='upload' || row.uploaded) && (stars==='all' || row.rating===Number(stars)));
    const counts=new Map();
    for (const row of filtered) for(const key of row.keys) counts.set(key,(counts.get(key)||0)+1);
    by('hcTotal').textContent='불만 리뷰 '+fmt(filtered.length)+'건';
    const reasons=by('hcReasons');
    reasons.replaceChildren();
    const add=(key,n)=>{
      const sub=Object.hasOwn(subtypeLabels,key);
      const button=element('button',undefined,sub?'btn hc-sub':'btn');
      button.type='button';button.dataset.reason=key;
      button.append(element('span',key==='all'?'전체 불만':reasonLabel(key)),element('b',fmt(n)+'건','num'));
      button.onclick=()=>showReason(filtered,key);
      reasons.append(button);
    };
    add('all',filtered.length);
    const entries=[...counts].filter(([key])=>!Object.hasOwn(subtypeLabels,key)).sort((a,b)=>b[1]-a[1] || reasonLabel(a[0]).localeCompare(reasonLabel(b[0]),'ko'));
    for (const [key,n] of entries) {
      add(key,n);
      if(key==='quantity')for(const sub of Object.keys(subtypeLabels))if (counts.has(sub)) add(sub,counts.get(sub));
    }
    showReason(filtered,counts.has(reason)?reason:'all');
  }
  function controls() {
    for(const button of by('hcRatings').children) {
      const active=button.dataset.stars===stars;
      button.classList.toggle('on',active);
      button.setAttribute('aria-pressed',String(active));
      button.onclick=()=>{
        stars=button.dataset.stars;
        controls();
        if(index)render();
      };
    }
    by('hcMore').onclick=nextPage;
    by('hcRetry').onclick=()=>{scopeKey=undefined;show(scope);};
  }
  function coverage() {
    const details=[index.fallback?'최신 분석은 이전 형식이어서 저장된 기준 분석의 원문을 표시합니다.':'마지막으로 완료된 AI 분석 결과입니다.'];
    const uploads=index.meta.uploaded_at_analysis;
    const status=window.BIBI_ANALYSIS?.status;
    const published=index.meta.uploadRevision??(index.run!=='baseline'?status?.processed_revision:undefined);
    if((Number.isSafeInteger(uploads) && scope.uploaded>uploads) ||
        (Number.isSafeInteger(published) && Number.isSafeInteger(status?.revision) && status.revision>published)) {
      details.push('이 분석 이후 추가된 업로드 리뷰는 다음 분석을 마치면 반영됩니다.');
    }
    by('hcCoverage').textContent=details.join(' ');
  }
  async function show(next) {
    const analysis=window.BIBI_ANALYSIS;
    const key=JSON.stringify([next,analysis?.snapshot]);
    if(scopeKey===key){if(index)coverage();return;}
    scopeKey=key;scope=next;
    const version=++generation;
    index=null;pageGeneration++;shown=0;visible=[];
    by('hcReviews').replaceChildren();by('hcReasons').replaceChildren();
    by('hcTotal').textContent=by('hcCoverage').textContent=by('hcListStatus').textContent='';
    by('hcListTitle').textContent='리뷰 원문';by('hcRetry').hidden=by('hcMore').hidden=true;
    by('hcStatus').textContent='AI 판정을 불러오는 중…';
    controls();
    try {
      await analysis?.ready;
      if(version!==generation)return;
      const data=await getIndex(analysis?.snapshot||'baseline');
      if(version!==generation)return;
      index=data;by('hcStatus').textContent='';coverage();render();
    } catch (_) {
      if(version!==generation)return;
      by('hcStatus').textContent='AI 판정을 불러오지 못했습니다.';
      by('hcRetry').hidden=false;
    }
  }
  window.BIBI_HIGH_COMPLAINTS={show};
})();
