(() => {
  'use strict';

  const byId = id => document.getElementById(id);
  const aspectLabels = new Map(Object.entries({
    taste:'맛·냄새', freshness:'신선도', quality:'제품 상태·하자', delivery:'배송', packaging:'포장',
    price:'가격·가성비', quantity:'크기·중량·수량', texture:'식감·물성', ingredient_composition:'재료 구성·비율',
    cooking_convenience:'조리 편의', cooking_result:'조리 결과·적합성', description_match:'설명과 실제의 일치',
    overall_satisfaction:'종합 만족',
  }));
  window.BIBI_ASPECTS = {
    label:key => aspectLabels.get(key),
    setLabels(rows) {
      for (const [key,label] of rows) {
        if (aspectLabels.has(key) && key !== 'quantity' && typeof label === 'string' && label) aspectLabels.set(key,label);
      }
    },
  };
  const count = value => value.toLocaleString('ko-KR');
  const node = (tag, text, className) => {
    const element = document.createElement(tag);
    if (text !== undefined) element.textContent = text;
    if (className) element.className = className;
    return element;
  };
  let scope, scopeKey, scopeChanged, rankRequest, reviewRequest, ranks, previous, selected;
  let display = 'table', limit = 15, rating = null;
  const cohort = () => rating === null ? '전체 별점' : rating + '점';

  function query(path, filters, extra = {}) {
    const params = new URLSearchParams();
    for (const key of ['from','to','category','product','source']) {
      if (filters[key]) params.set(key,filters[key]);
    }
    for (const [key,value] of Object.entries({rating,...extra})) {
      if (value !== null && value !== undefined) params.set(key,value);
    }
    return '/api/keywords/ratings/' + path + '?' + params;
  }

  async function read(url, signal) {
    const response = await fetch(url,{credentials:'same-origin',cache:'no-store',signal});
    if (!response.ok) throw Object.assign(new Error('keyword request failed'),{status:response.status});
    return response.json();
  }

  function validateRank(data) {
    if (!Array.isArray(data?.rows) || !Number.isSafeInteger(data.review_count) || data.review_count < 0 ||
        data.revision == null || data.rows.some(row => !row || typeof row.id !== 'string' ||
          typeof row.label !== 'string' || !Number.isSafeInteger(row.reviews) || row.reviews < 1 ||
          row.reviews > data.review_count)) throw new Error('invalid keyword ranking');
    return data;
  }

  function hideReviews() {
    reviewRequest?.abort();
    reviewRequest = undefined;
    selected = undefined;
    byId('kwEv').hidden = true;
    byId('kwEvL').replaceChildren();
    byId('kwMore').hidden = true;
  }

  function renderRanks() {
    if (!ranks) return;
    const list = byId('kwList');
    const rows = ranks.rows.slice(0,limit);
    const previousRanks = previous && new Map(previous.rows.map(({ id },index) => [id,index+1]));
    list.replaceChildren();
    list.className = display === 'cloud' ? 'kwc p' : 'kwl p';
    byId('kwReviewCount').textContent = '대상 리뷰 ' + count(ranks.review_count) + '건';
    if (!rows.length) {
      list.append(node('div','이 범위에 집계된 키워드가 없습니다.','empty'));
      return;
    }
    if (display === 'table') {
      const head = node('div',undefined,'hd');
      head.append(node('span','순위'),node('span','키워드'),node('span'),node('span','언급 리뷰'),node('span','순위 변화'));
      list.append(head);
    }
    for (const [index,row] of rows.entries()) {
      const active = selected?.id === row.id;
      const button = node('button',undefined,(display === 'cloud' ? 'kc' : 'kr') + (active ? ' on' : ''));
      button.type = 'button';
      button.setAttribute('aria-pressed',String(active));
      button.setAttribute('title',row.label + ' · 언급 리뷰 ' + count(row.reviews) + '건 · 원문 보기');
      button.onclick = () => select(row);
      if (display === 'cloud') {
        button.style.fontSize = (13 + Math.sqrt(row.reviews / rows[0].reviews) * 22) + 'px';
        button.style.setProperty('--k',(45 + row.reviews / rows[0].reviews * 55).toFixed(0) + '%');
        button.append(document.createTextNode(row.label),node('sup',count(row.reviews)));
      } else {
        const bar = node('span',undefined,'bar');
        const fill = node('i');
        fill.style.width = (row.reviews / rows[0].reviews * 100).toFixed(1) + '%';
        bar.append(fill);
        const before = previousRanks?.get(row.id);
        const change = !previousRanks ? '–' : !before ? '새로 등장' :
          before > index + 1 ? '▲ ' + (before - index - 1) : before < index + 1 ? '▼ ' + (index + 1 - before) : '–';
        button.append(node('span',index+1,'rk num'),node('span',row.label,'w'),bar,
          node('span',count(row.reviews) + '건','num c'),node('span',change,'num d eq'));
      }
      list.append(button);
    }
  }

  function writeOriginal(parent, text, matches) {
    const valid = Array.isArray(matches) ? matches.filter(span => Number.isInteger(span?.start) &&
      Number.isInteger(span.end) && span.start >= 0 && span.start < span.end && span.end <= text.length)
      .sort((a,b) => a.start-b.start || b.end-a.end) : [];
    let start = 0;
    for (const span of valid) {
      if (span.start < start) continue;
      parent.append(document.createTextNode(text.slice(start,span.start)),node('mark',text.slice(span.start,span.end)));
      start = span.end;
    }
    parent.append(document.createTextNode(text.slice(start)));
  }

  function reviewRow(row) {
    const review = node('article',undefined,'rv');
    const meta = node('div',undefined,'meta');
    meta.append(node('b',row.product_name),node('time',row.date,'num'),node('span',row.rating+'점','stars'));
    const original = node('p');
    original.style.whiteSpace = 'pre-wrap';
    original.style.overflowWrap = 'anywhere';
    writeOriginal(original,row.text,row.matches);
    review.append(meta,original);
    return review;
  }

  async function loadPage() {
    if (!selected || reviewRequest) return;
    const group = selected;
    const request = reviewRequest = new AbortController();
    const more = byId('kwMore');
    more.hidden = true;
    byId('kwEvN').textContent = '리뷰 원문을 불러오는 중…';
    try {
      const data = await read(query('reviews',scope,{group:group.id,cursor:group.cursor,
        revision:ranks.revision,limit:25}),request.signal);
      if (reviewRequest !== request || selected !== group) return;
      if (!Array.isArray(data.rows) || data.total !== group.reviews || data.revision !== ranks.revision ||
          (data.next_cursor && typeof data.next_cursor !== 'string') ||
          (data.next_cursor && group.cursor === data.next_cursor)) throw new Error('invalid review page');
      if (data.rows.some(row => typeof row?.id !== 'string' || typeof row.text !== 'string' ||
          typeof row.product_name !== 'string' || typeof row.date !== 'string' ||
          !Number.isInteger(row.rating) || row.rating < 1 || row.rating > 5 ||
          (rating !== null && row.rating !== rating))) {
        throw new Error('invalid review data');
      }
      for (const row of data.rows) {
        if (group.seen.has(row.id)) continue;
        group.seen.add(row.id);
        byId('kwEvL').append(reviewRow(row));
      }
      group.cursor = data.next_cursor || null;
      byId('kwEvN').textContent = group.seen.size || group.cursor ? '일치하는 리뷰 ' + count(data.total) +
        '건 중 ' + count(group.seen.size) + '건 표시 · 최신순' : '이 범위에 일치하는 원문이 없습니다.';
      more.hidden = !group.cursor;
      more.textContent = '원문 더 보기';
      more.onclick = loadPage;
    } catch (error) {
      if (reviewRequest !== request || selected !== group) return;
      byId('kwEvN').textContent = error.status === 409 ? '리뷰가 갱신됐습니다. 키워드 순위부터 다시 불러오세요.' :
        error.status === 401 ? '비밀번호를 입력해 대시보드를 다시 열어 주세요.' : '리뷰 원문을 불러오지 못했습니다.';
      more.hidden = false;
      more.textContent = error.status === 409 ? '키워드 다시 불러오기' : '원문 다시 시도';
      more.onclick = error.status === 409 ? () => setScope(scope,scopeChanged,true) : loadPage;
    } finally {
      if (reviewRequest === request) reviewRequest = undefined;
    }
  }

  function select(row) {
    const alreadySelected = selected?.id === row.id;
    hideReviews();
    if (!alreadySelected) {
      selected = { ...row,seen:new Set(),cursor:null };
      byId('kwEv').hidden = false;
      byId('kwEvT').textContent = row.label + ' · ' + cohort() + ' 리뷰 원문';
      byId('kwEvT').focus?.({preventScroll:true});
      byId('kwEv').scrollIntoView?.({block:'nearest'});
      loadPage();
    }
    renderRanks();
  }

  async function setScope(next, changed, force = false) {
    scopeChanged = changed;
    const key = JSON.stringify([next.from,next.to,next.category,next.product,next.source,next.epoch,rating]);
    if (key === scopeKey && !force) return;
    scopeKey = key;
    scope = next;
    rankRequest?.abort();
    hideReviews();
    ranks = previous = undefined;
    byId('kwList').replaceChildren();
    byId('kwReviewCount').textContent = '';
    byId('kwListTitle').textContent = cohort() + ' 키워드';
    scopeChanged?.({cohort:cohort(),labels:[]});
    const status = byId('kwRankStatus'), retry = byId('kwRankRetry');
    byId('kwRange').textContent = '집계 월 ' + next.from.replace('-','.') + ' ~ ' + next.to.replace('-','.') +
      ' · ' + (next.category || '전체 카테고리') + ' · ' + (next.source === 'upload' ? '올린 리뷰만' : '기존·업로드 리뷰') +
      (next.productName ? ' · ' + next.productName : '');
    status.textContent = '키워드를 불러오는 중…';
    retry.hidden = true;
    retry.onclick = () => setScope(scope,scopeChanged,true);
    const request = rankRequest = new AbortController();
    try {
      const data = await read(query('rank',next),request.signal);
      if (rankRequest !== request) return;
      ranks = validateRank(data);
      status.textContent = '';
      renderRanks();
      scopeChanged?.({cohort:cohort(),labels:ranks.rows.map(row => row.label)});
      if (next.previousFrom && next.previousTo) {
        const comparison = await read(query('rank',{...next,from:next.previousFrom,to:next.previousTo},
          {revision:ranks.revision}),request.signal);
        if (rankRequest !== request) return;
        previous = validateRank(comparison);
        renderRanks();
        byId('kwRange').textContent += ' · 직전 같은 길이의 기간과 순위를 비교합니다.';
      }
    } catch (error) {
      if (rankRequest !== request || ranks) return;
      status.textContent = error.status === 401 ? '비밀번호를 입력해 대시보드를 다시 열어 주세요.' :
        '키워드 자료를 불러오지 못했습니다.';
      retry.hidden = false;
    }
  }

  byId('kwEvX').onclick = () => { hideReviews(); renderRanks(); };
  byId('kwRating').onclick = event => {
    const button = event.target.closest('button');
    if (!button) return;
    const value = button.dataset.v === 'all' ? null : Number(button.dataset.v);
    if (value === rating || (value !== null && (!Number.isInteger(value) || value < 1 || value > 5))) return;
    rating = value;
    for (const option of byId('kwRating').children) {
      option.classList.toggle('on',option === button);
      option.setAttribute('aria-pressed',String(option === button));
    }
    if (scope) setScope(scope,scopeChanged);
  };
  for (const [id, update] of [['kwView',value => display = value],['kwTop',value => limit = Number(value)]]) {
    const group = byId(id);
    group.onclick = event => {
      const button = event.target.closest('button');
      if (!button) return;
      update(button.dataset.v);
      for (const child of group.children) child.classList.toggle('on',child === button);
      renderRanks();
    };
  }
  window.BIBI_KEYWORDS = {setScope};
})();
