(function () {
  'use strict';
  const aspects = {taste:'맛·냄새',freshness:'신선도',quality:'제품 상태·하자',delivery:'배송',packaging:'포장',price:'가격·가성비',quantity:'크기·중량·수량',texture:'식감·물성',ingredient_composition:'재료 구성·비율',cooking_convenience:'조리 편의',cooking_result:'조리 결과·적합성',description_match:'설명과 실제의 일치',overall_satisfaction:'종합 만족'};
  const quantitySubreasons = {size:'크기',weight:'중량',count:'수량'};
  const $ = id => document.getElementById(id);
  const el = (tag, value) => { const node = document.createElement(tag); if (value != null) node.textContent = value; return node; };
  function button(title, action) { const b=el('button',title); b.type='button'; b.className='btn'; b.onclick=action; return b; }
  const titleFor = key => window.BIBI_ASPECTS?.label(key) || aspects[key] || key;
  const evidenceTitle = item => item.aspect==='quantity' && Object.hasOwn(quantitySubreasons,item.subreason)
    ? quantitySubreasons[item.subreason] : titleFor(item.aspect);
  let panel, snapshot, operations, queueCursor, queueRequest=0, selected=null, pendingId=null, modelRequest=0;
  let draft = {type:'dismiss', reasons:[]}, weekEvents=null;
  let reportWeeks=new Map(), reportState='loading', reportSource={};
  let reportMode='period', chosenRange=null, initializedRange=false, previousPrintTitle=null;
  const causeNames={current_issue:'이번 구매에서 겪은 문제',ambiguous:'문맥만으로 판단하기 어려움',
    other_target:'다른 상품·사람에 대한 평가',prior_purchase:'이전 구매 경험',hypothetical_resolved:'가정 또는 해소된 우려',
    neutral_positive:'중립 설명 또는 칭찬',wrong_aspect:'다른 불만 이유',nonspecific_duplicate:'구체적 이유와 중복'};
  const verdictNames={supported:'근거 있음',rejected:'오탐 의심',uncertain:'판정 보류'};
  let postDraft=null, postShown=0, postShards=new Map();
  const notice = message => { $('opsMsg').textContent=message; };
  const reviews = () => window.UPL?.rows || new Map();
  const label = row => row.name+' · '+row.r+'점 · '+(row.review_id || '번호 없음');
  function choose(key) {
    const row=reviews().get(key); if(!row) return;
    if(selected!==key){selected=key; draft={type:'dismiss',reasons:[]}; pendingId=null;postDraft=null;}
    $('opsTitle').textContent=label(row); $('opsRaw').textContent=row.raw_txt??row.txt;
    $('opsProposal').hidden=false; $('opsDecision').value=draft.type; paintReasons();
  }
  function paintReasons() {
    const box=$('opsReasons'); box.replaceChildren(); $('opsEvidence').hidden=!draft.type||draft.type==='dismiss';
    if($('opsEvidence').hidden) return;
    if(!draft.reasons.length)draft.reasons.push({aspect:'quality',quote:''});
    draft.reasons.forEach((item,i)=>{
      const wrap=el('div'), select=el('select'), quote=el('input');
      select.setAttribute('aria-label','불만 이유 '+(i+1)); quote.setAttribute('aria-label','원문 근거 '+(i+1));
      for(const key of Object.keys(aspects)){
        if(key==='quantity'){
          for(const [code,title] of Object.entries(quantitySubreasons))select.add(new Option(title,key+':'+code));
          select.add(new Option(titleFor(key)+' (세부 구분 없음)',key));
        }else select.add(new Option(titleFor(key),key));
      }
      select.value=item.subreason?item.aspect+':'+item.subreason:item.aspect;
      quote.placeholder='원문에서 복사한 구절';quote.maxLength=500;quote.required=true;quote.value=item.quote;
      select.onchange=()=>{
        const [aspect,subreason]=select.value.split(':');item.aspect=aspect;
        if(subreason)item.subreason=subreason;else delete item.subreason;
        pendingId=null;
      };quote.oninput=()=>{item.quote=quote.value;pendingId=null;};
      wrap.append(select,quote,button('제거',()=>{draft.reasons.splice(i,1);pendingId=null;paintReasons();}));box.append(wrap);
    });
  }
  async function api(action, body) {
    const options={credentials:'same-origin',cache:'no-store',signal:AbortSignal.timeout(25000)};
    if(body){options.method='POST';options.headers={'content-type':'application/json'};options.body=JSON.stringify(body);}
    const response=await fetch('/api/review-corrections/'+action,options), result=await response.json();
    if(!response.ok)throw Error(result.error||'검수함 연결을 확인해 주세요.');return result;
  }
  async function propose(event) {
    event.preventDefault();const row=reviews().get(selected);if(!row)return;
    if(!draft.type){notice('원문을 확인하고 정정 내용을 선택해 주세요.');return;}
    if(postDraft && (postDraft.run!==snapshot || postDraft.raw!==(row.raw_txt??row.txt) || postDraft.pid!==String(row.pid))){
      notice('원문 또는 분석이 바뀌었습니다. 최신 Claude 판정을 다시 열어 주세요.');return;
    }
    const evidence=draft.type==='dismiss'?[]:draft.reasons.map(({aspect,quote,subreason})=>({aspect,quote:quote.trim(),
      ...(subreason?{subreason}:{})}));
    const raw=row.raw_txt??row.txt;
    if(evidence.some(item=>!item.quote||raw.indexOf(item.quote)<0||raw.indexOf(item.quote)!==raw.lastIndexOf(item.quote))){notice('근거마다 원문에서 한 번만 나오는 구절을 복사해 주세요.');return;}
    const submit=event.submitter;if(submit)submit.disabled=true;
    const id=pendingId||(pendingId=crypto.randomUUID());
    try{await api('submit',{id,review_key:selected,decision:draft.type==='dismiss'?'dismiss':'correct',evidence});
      notice('검수 요청을 저장했습니다. 확정하면 해당 판정으로 재분류합니다.');selected=null;pendingId=null;postDraft=null;$('opsProposal').hidden=true;$('opsState').value='pending';await loadQueue();
    }catch(e){notice(e.message);}finally{if(submit)submit.disabled=false;}
  }
  async function decide(item, approved, control) {
    control.disabled=true;
    try{await api('decide',{id:item.id,approved});notice(approved?'판정을 확정했습니다. 리뷰와 불만 이유는 다음 모델 학습자료에 저장됐습니다. 분석 PC가 현재 판정을 반영하면 완료 목록으로 이동합니다.':'요청을 반려했습니다.');await loadQueue();}
    catch(e){notice(e.message);}finally{control.disabled=false;}
  }
  async function loadQueue(more=false){
    const box=$('opsQueue'), state=$('opsState').value, seq=++queueRequest;
    if(!more){queueCursor=null;box.textContent='검수 요청을 불러오는 중입니다.';}
    $('opsMore').hidden=true;
    try{const params=new URLSearchParams({state});if(more&&queueCursor)params.set('cursor',queueCursor);
      const data=await api('list?'+params);if(seq!==queueRequest)return;
      if(!more){box.replaceChildren();weekEvents=data.week_events||null;paintGroups();}
      for(const item of data.items){
        const card=el('article'),row=reviews().get(item.review_key);
        card.append(el('strong',row?label(row):(item.product_id+' · '+item.review_id)),
          el('p',item.decision==='dismiss'?'확정 요청 판정 · 불만 아님':'확정 요청 판정 · '+item.evidence.map(evidenceTitle).join(', ')));
        if(item.superseded)card.append(el('p','더 최근에 확정한 판정으로 대체됐습니다.'));
        if(row)card.append(el('blockquote',row.raw_txt??row.txt));
        for(const entry of item.evidence)card.append(el('p',evidenceTitle(entry)+' · '+entry.quote));
        if(state==='pending')for(const [caption,ok] of [['확정 후 재분류',true],['반려',false]])card.append(button(caption,e=>decide(item,ok,e.currentTarget)));
        box.append(card);
      }
      if(!box.childElementCount)box.textContent='이 상태의 검수 요청이 없습니다.';
      queueCursor=data.next_cursor||null;$('opsMore').hidden=!queueCursor;
    }catch(e){if(seq===queueRequest){box.textContent=e.message;weekEvents=null;paintGroups();}}
  }
  function topicList(target,group,examples){
    target.replaceChildren();
    if(!group){target.textContent='분석 PC가 업로드별 결과를 처음 게시하면 표시됩니다.';return;}
    if(!group.topics.length){target.textContent='이 기간에 분류된 불만이 없습니다.';return;}
    for(const topic of group.topics){
      const subtypes=Object.entries(quantitySubreasons).filter(([id])=>topic.quantity_subreasons?.[id])
        .map(([id,label])=>label+' '+topic.quantity_subreasons[id]+'건');
      const title=topic.name+' · '+titleFor(topic.aspect)+' · '+topic.count+'건 (4~5점 '+topic.high_rating+'건)'+
        (subtypes.length?' · '+subtypes.join(' · '):'');
      if(!examples){target.append(el('p',title));continue;}
      const details=el('details');details.append(el('summary',title));
      for(const ex of topic.examples){
        const typed=Object.entries(quantitySubreasons).map(([code,label])=>[label,ex.quantity_subreasons?.[code]]);
        const inline=typed.filter(([,excerpt])=>excerpt===ex.excerpt).map(([label])=>label);
        const entry=el('p',ex.rating+'점 · '+(inline.length?inline.join('·')+' · ':'')+ex.excerpt+' ');
        entry.append(button('리뷰 검수',()=>{
          const direct='#'+ex.review_id;const key=reviews().has(direct)?direct:[...reviews()].find(([,r])=>r.review_id===ex.review_id)?.[0];
          if(key){choose(key);$('opsTitle').scrollIntoView({block:'center'});}else notice('원문 리뷰를 불러온 뒤 다시 확인해 주세요.');
        }));details.append(entry);
        for(const [label,excerpt] of typed){
          if(excerpt&&excerpt!==ex.excerpt)details.append(el('p',label+' · '+excerpt));
        }
      }target.append(details);
    }
  }
  function groupNote(g){return '새로 저장한 리뷰 '+g.reviews+'건 · 불만이 있는 리뷰 '+g.complaints+'건';}
  async function postDetail(item,run) {
    const shard=item.shard;
    if(!Number.isInteger(shard)||shard<0||shard>9999)throw Error();
    if(!postShards.has(shard)){
      const cache=postShards;
      const task=fetch('fl/s'+String(shard).padStart(2,'0')+'.json?ai_run='+encodeURIComponent(run),
        {credentials:'same-origin',cache:'no-store'}).then(async response=>{
          if(!response.ok)throw Error();return response.json();
        }).catch(e=>{cache.delete(shard);throw e;});
      cache.set(shard,task);
    }
    const shardData=await postShards.get(shard);
    const detail=shardData[item.product_id]?.post_review?.[item.review_id];
    if(detail?.text_hash!==item.text_hash || !Array.isArray(detail.verdicts) || !Array.isArray(detail.findings))throw Error();
    return detail;
  }
  async function showPost(item,key,box,run,seq) {
    if(seq!==modelRequest)return;
    box.textContent='근거를 불러오는 중입니다.';
    try{
      const row=reviews().get(key), raw=row?.raw_txt??row?.txt;
      if(typeof raw!=='string'||String(row.pid)!==item.product_id)throw Error();
      const digest=await crypto.subtle.digest('SHA-256',new TextEncoder().encode(raw));
      if(Array.from(new Uint8Array(digest),n=>n.toString(16).padStart(2,'0')).join('')!==item.text_hash)throw Error();
      const detail=await postDetail(item,run);if(seq!==modelRequest)return;
      box.replaceChildren(el('blockquote',raw));
      for(const v of detail.verdicts){
        const different=detail.different_evidence?.includes(v.aspect);
        box.append(el('strong',titleFor(v.aspect)+' · '+verdictNames[v.decision]+(different?' · 근거 문장 다름':'')));
        for(const m of (detail.model_evidence||[]).filter(m=>m.aspect===v.aspect))box.append(el('p','모델 근거 · '+m.quote));
        box.append(el('p','Claude 판정 · '+(causeNames[v.cause]||v.cause)),el('blockquote',v.quote));
        for(const context of v.context)box.append(el('p','관련 문장 · '+context));
      }
      if(detail.findings.length){
        box.append(el('strong','Claude가 확인한 불만'));
        for(const f of detail.findings){
          box.append(el('p',titleFor(f.aspect)+' · '+f.quote));
          for(const context of f.context)box.append(el('p','관련 문장 · '+context));
        }
      }
      box.append(button('검수 요청 작성',()=>{
        if(seq!==modelRequest || (reviews().get(key)?.raw_txt??reviews().get(key)?.txt)!==raw){
          notice('최신 원문을 다시 열어 주세요.');return;
        }
        const pending=detail.verdicts.some(v=>v.decision==='uncertain');
        const reasons=detail.findings.map(f=>{
          const quote=f.quote.trim();
          return {aspect:f.aspect,quote:quote && quote.length<=500 && raw.indexOf(quote)>=0 &&
            raw.indexOf(quote)===raw.lastIndexOf(quote)?quote:''};
        });
        const rejectedAll=detail.verdicts.length>0 && detail.verdicts.every(v=>v.decision==='rejected');
        choose(key);pendingId=null;postDraft={run,raw,pid:item.product_id};
        draft={type:pending?'':reasons.length?'correct':rejectedAll?'dismiss':'',reasons};
        $('opsDecision').value=draft.type;paintReasons();
        notice(pending?'판정 보류인 이유와 원문을 확인하고 정정 내용을 선택해 주세요.':'유지할 불만 이유와 원문 근거를 확인한 뒤 저장하세요.');
        $('opsTitle').scrollIntoView({block:'center'});
      }));
    }catch{if(seq===modelRequest)box.textContent='현재 원문과 검수 근거를 대조할 수 없습니다. 공유 리뷰를 새로고침한 뒤 다시 열어 주세요.';}
  }
  function paintPost(more=false) {
    const list=$('opsClaudeList'), next=$('opsClaudeMore'), status=$('opsClaudeStatus');
    if(!more){postShown=0;list.replaceChildren();}
    next.hidden=true;
    const post=operations?.post_review;
    if(!post){status.textContent='분석 PC가 Claude 사후 검수 결과를 게시하면 여기에 표시됩니다.';return;}
    if(post.schema!==1||!Array.isArray(post.items)){status.textContent='사후 검수 결과 형식을 확인할 수 없습니다.';return;}
    status.textContent=post.items.length?'확인이 필요한 리뷰 '+post.items.length.toLocaleString('ko-KR')+'건':'이번 분석에서 확인이 필요한 리뷰가 없습니다.';
    const run=snapshot,seq=modelRequest;
    const slice=post.items.slice(postShown,postShown+15), byId=new Map();
    const missing=new Set(slice.map(i=>i.review_id).filter(id=>!reviews().has('#'+id)));
    if(missing.size)for(const [key,row] of reviews())if(missing.has(row.review_id)&&!byId.has(row.review_id))byId.set(row.review_id,key);
    for(const item of slice){
      const key=reviews().has('#'+item.review_id)?'#'+item.review_id:byId.get(item.review_id);
      const row=reviews().get(key),card=el('article'), detail=el('div');
      card.append(el('strong',row?label(row):'리뷰 '+item.review_id),button('원문과 판정 보기',()=>showPost(item,key,detail,run,seq)),detail);
      list.append(card);
    }
    postShown+=slice.length;next.hidden=postShown>=post.items.length;next.onclick=()=>paintPost(true);
  }
  const dayMs=86400000;
  const number=n=>n.toLocaleString('ko-KR');
  const percent=(part,total)=>total?(100*part/total).toFixed(2)+'%':'—';
  function reportElement(tag,cls,text){
    const element=el(tag,text);element.className=cls;return element;
  }
  function reportStyles(){
    if(document.getElementById('periodReportStyles'))return;
    const sheet=el('style');sheet.id='periodReportStyles';
    sheet.textContent=`
      .period-sheet{--rp-ink:var(--fg,#182937);--rp-muted:var(--muted,#526675);--rp-border:var(--line,#d4dfe4);--rp-primary:#168491;--rp-low:#bc5b32;color:var(--rp-ink);font-variant-numeric:tabular-nums;margin:1.25rem 0 0}
      .period-sheet *{box-sizing:border-box}.period-sheet h4,.period-sheet h5,.period-sheet p,.period-sheet figure{margin:0}
      .period-sheet .rp-head{border-top:3px solid var(--rp-primary);padding:12px 0 8px;font-size:1.18rem;line-height:1.4}
      .period-sheet .rp-caption{color:var(--rp-muted);font-size:.85rem;line-height:1.5}
      .period-sheet .rp-section{margin:22px 0 9px;font-weight:750;font-size:1.12rem;line-height:1.4}
      .period-sheet .rp-metrics{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:10px;margin:12px 0 0}
      .period-sheet .rp-metric{border-left:2px solid var(--rp-border);padding:4px 9px;min-width:0}
      .period-sheet .rp-metric strong{display:block;font-weight:750;font-size:clamp(18px,2.7vw,29px);line-height:1.4;letter-spacing:-.035em}
      .period-sheet .rp-label{font-size:.83rem;color:var(--rp-muted)}.period-sheet .rp-delta{font-size:.82rem}
      .period-sheet .rp-chart{display:block;width:100%;height:auto;color:var(--rp-ink)}.period-sheet svg text{font:13px system-ui,sans-serif;fill:currentColor}
      .period-sheet .rp-chartbox{overflow-x:auto}.period-sheet .rp-chart{min-width:382px}
      .period-sheet .rp-ratings{display:flex;height:16px;margin:8px 0 10px;overflow:hidden;border-radius:3px;background:var(--rp-border)}
      .period-sheet .rp-ratinglabels{display:flex;gap:8px 23px;flex-wrap:wrap;font-size:.9rem}
      .period-sheet .rp-ratinglabels i{display:inline-block;width:9px;height:9px;margin-right:5px}
      .period-sheet .rp-findings{border-left:3px solid var(--rp-low);padding:3px 12px;margin:10px 0;font-size:.94rem;line-height:1.65}
      .period-sheet .rp-reason{display:grid;grid-template-columns:minmax(78px,14%) 1fr minmax(115px,auto);align-items:center;gap:12px;margin:8px 0;font-size:.92rem}
      .period-sheet .rp-track{display:block;background:var(--rp-border);height:9px;border-radius:3px;overflow:hidden}.period-sheet .rp-track i{display:block;background:var(--rp-primary);height:100%}
      .period-sheet .rp-table{width:100%;border-collapse:collapse;font-size:.89rem;table-layout:fixed}
      .period-sheet .rp-table th,.period-sheet .rp-table td{padding:6px 5px;text-align:right;border:0;border-bottom:1px solid var(--rp-border);vertical-align:middle;white-space:normal;line-height:1.45;overflow-wrap:anywhere}
      .period-sheet .rp-table th{font-weight:650;color:var(--rp-muted)}.period-sheet .rp-table tr>:first-child{text-align:left;width:50%}
      .period-sheet .rp-detail{margin-top:25px}.period-sheet details summary{cursor:pointer;font-size:.87rem}
      @media(max-width:680px){.period-sheet .rp-metrics{grid-template-columns:repeat(2,minmax(0,1fr))}.period-sheet .rp-table{font-size:.78rem}.period-sheet .rp-table tr>:first-child{width:40%}}
      @media print{
        body.ops-print,body.ops-print main,body.ops-print #opsPanel,body.ops-print #opsReport{background:white!important;color:#172d38!important}
        body.ops-print #opsReport{height:auto!important;overflow:visible!important;border:0!important;padding:0!important;margin:0!important}
        body.ops-print #opsWeekBody{margin:0!important}.period-sheet{--rp-ink:#172d38;--rp-muted:#4a626b;--rp-border:#cdd9df;color:#172d38;font-size:10pt;margin:3mm 0 0;print-color-adjust:exact;-webkit-print-color-adjust:exact}
        .period-sheet .rp-detail{break-before:page;page-break-before:always;margin:0;padding-top:5mm}.period-sheet .rp-metrics{grid-template-columns:repeat(4,minmax(0,1fr));gap:3mm}.period-sheet .rp-metric strong{font-size:19pt}
        .period-sheet .rp-section{margin:6mm 0 2mm;font-size:13pt}.period-sheet .rp-head{font-size:14pt;padding-top:4mm}.period-sheet .rp-chartbox{overflow:visible}.period-sheet .rp-chart{min-width:0}
        .period-sheet .rp-table{font-size:9.5pt}.period-sheet .rp-table th,.period-sheet .rp-table td{padding:1.8mm 1mm}.period-sheet .rp-table tr>:first-child{width:50%}
        .period-sheet tr,.period-sheet figure,.period-sheet .rp-metrics{break-inside:avoid}.period-sheet details{display:none}
      }`;
    document.head.append(sheet);
  }
  function sectionTitle(parent,title){parent.append(reportElement('h5','rp-section',title));}
  function change(current,previous,unit,digits){
    if(current==null||previous==null)return '직전 값 없음';
    const delta=Number((current-previous).toFixed(digits));
    return delta===0?'직전과 동일':'직전보다 '+Math.abs(delta).toLocaleString('ko-KR',{minimumFractionDigits:digits})+unit+' '+(delta>0?'증가':'감소');
  }
  function metric(grid,label,value,id,delta){
    const cell=reportElement('div','rp-metric');
    const amount=el('strong',value);if(id)amount.id=id;
    cell.append(reportElement('span','rp-label',label),amount);
    if(delta)cell.append(reportElement('span','rp-delta',delta));grid.append(cell);
  }
  function trendChart(trend){
    const bins=trend.bins, container=reportElement('figure','rp-chartbox');
    const svgNode=(tag,attrs,text)=>{
      const node=document.createElementNS('http://www.w3.org/2000/svg',tag);
      for(const [key,value] of Object.entries(attrs))node.setAttribute(key,String(value));
      if(text!=null)node.textContent=text;return node;
    };
    const svg=svgNode('svg',{viewBox:'0 0 760 220',class:'rp-chart',role:'img','aria-label':trend.unit+'별 리뷰 건수 막대와 저평점 비율 꺾은선'});
    const left=64,right=739,gap=(right-left)/bins.length,x=i=>left+(i+.5)*gap;
    const maxN=Math.max(1,...bins.map(b=>b.reviews)),maxRate=Math.max(1,...bins.map(b=>Math.ceil(b.lowRate||0)));
    const yRate=rate=>178-42*rate/maxRate;
    const annotate=(x,y,text,anchor='start')=>svg.append(svgNode('text',{x,y,'text-anchor':anchor},text));
    const level=y=>svg.append(svgNode('line',{x1:left,y1:y,x2:right,y2:y,stroke:'var(--rp-border)','stroke-width':1}));
    annotate(1,15,'리뷰 수 (건)');annotate(1,120,'저평점 비율 (%)');level(32);level(88);level(136);level(178);
    annotate(left-6,37,number(maxN),'end');annotate(left-6,91,'0','end');
    annotate(left-6,140,String(maxRate),'end');annotate(left-6,181,'0','end');
    let segments='';
    bins.forEach((bin,i)=>{
      const width=Math.min(gap*.72,64),height=56*bin.reviews/maxN,tip=bin.from+' ~ '+bin.to+' · 리뷰 '+number(bin.reviews)+'건 · 저평점 '+percent(bin.low,bin.reviews);
      if(height){const bar=svgNode('rect',{x:x(i)-width/2,y:88-height,width,height,fill:'var(--rp-primary)'});bar.append(svgNode('title',{},tip));svg.append(bar);}
      if(bin.lowRate!==null)segments+=(i>0&&bins[i-1].lowRate!==null?' L':' M')+x(i)+' '+yRate(bin.lowRate);
    });
    svg.append(svgNode('path',{d:segments,fill:'none',stroke:'var(--rp-low)','stroke-width':2.7}));
    bins.forEach((b,i)=>{if(b.lowRate!==null){const dot=svgNode('circle',{cx:x(i),cy:yRate(b.lowRate),r:2.6,fill:'var(--rp-low)'});dot.append(svgNode('title',{},b.from+' · 저평점 '+percent(b.low,b.reviews)));svg.append(dot);}});
    const indices=new Set([0,Math.round((bins.length-1)/3),Math.round((bins.length-1)*2/3),bins.length-1]);
    for(const i of indices)annotate(x(i),204,trend.unit==='월'||trend.unit==='년'?bins[i].key:bins[i].from.slice(5),'middle');
    container.append(svg);
    const exact=el('details');exact.append(el('summary','구간별 정확한 수치 보기'));
    const t=reportElement('table','rp-table');const head=el('tr');
    for(const s of ['기간','리뷰 수','저평점 수','저평점 비율'])head.append(el('th',s));t.append(head);
    for(const b of bins){const row=el('tr');for(const v of [b.from===b.to?b.from:b.from+' ~ '+b.to,number(b.reviews),number(b.low),percent(b.low,b.reviews)])row.append(el('td',v));t.append(row);}
    exact.append(t);container.append(exact);return container;
  }
  function productTable(parent,title,products){
    if(!products.length)return;
    sectionTitle(parent,title);const table=reportElement('table','rp-table'),head=el('thead'),labels=el('tr');
    for(const s of ['상품','리뷰 수','평균 별점','저평점 수','저평점 비율'])labels.append(el('th',s));
    head.append(labels);table.append(head);const body=el('tbody');
    for(const p of products){const row=el('tr');
      for(const v of [p.name,number(p.reviews)+'건',p.average.toFixed(2)+'점',number(p.low)+'건',percent(p.low,p.reviews)])row.append(el('td',v));
      body.append(row);}
    table.append(body);parent.append(table);
  }
  function showPeriodDetails(box,s){
    reportStyles();
    const sheet=reportElement('article','period-sheet'), overview=el('div'), detail=reportElement('div','rp-detail');
    sheet.append(overview,detail);box.append(sheet);
    const dateRange=s.from+' ~ '+s.to;
    overview.append(reportElement('h4','rp-head',dateRange+' · 리뷰 작성일 기준'));
    if(s.coverage&&(s.coverage.from!==s.from||s.coverage.to!==s.to))overview.append(reportElement('p','rp-caption','자료가 있는 기간 '+s.coverage.from+' ~ '+s.coverage.to));
    const prev=s.comparison;
    overview.append(reportElement('p','rp-caption',prev?'직전 같은 길이의 기간과 비교 · '+prev.from+' ~ '+prev.to:
      s.storageError?'공유 자료 수신이 완료되면 직전 기간 비교를 확인할 수 있습니다.':'선택 기간과 직전 같은 길이의 기간을 모두 포함하는 자료가 없어 증감을 계산할 수 없습니다.'));
    const kpis=reportElement('div','rp-metrics');overview.append(kpis);
    metric(kpis,'리뷰 수',number(s.reviews)+'건','opsPeriodTotal',prev&&change(s.reviews,prev.reviews,'건',0));
    metric(kpis,'평균 별점',s.average.toFixed(2)+'점','opsPeriodAverage',prev&&change(s.average,prev.average,'점',2));
    metric(kpis,'저평점 비율 (1~3점)',percent(s.low,s.reviews),null,prev&&change(100*s.low/s.reviews,prev.reviews?100*prev.low/prev.reviews:null,'%p',2));
    metric(kpis,'불만 표현 언급률',percent(s.ruleComplaints,s.reviews),null,prev&&change(100*s.ruleComplaints/s.reviews,prev.reviews?100*prev.ruleComplaints/prev.reviews:null,'%p',2));
    if(s.trend?.bins.length){sectionTitle(overview,s.trend.unit+'별 리뷰 수와 저평점 비율');
      overview.append(trendChart(s.trend));
      const observed=s.trend.bins.filter(b=>b.reviews>0);
      if(s.low>0&&observed.length>1){
        const most=observed.reduce((a,b)=>b.low>a.low?b:a);
        const highest=observed.reduce((a,b)=>b.lowRate>a.lowRate?b:a);
        const note=reportElement('div','rp-findings');
        const span=b=>b.from===b.to?b.from:b.from+' ~ '+b.to;
        const stats=b=>'전체 '+number(b.reviews)+'건 중 저평점 '+number(b.low)+'건 ('+percent(b.low,b.reviews)+')';
        note.append(el('p',(most===highest?'저평점 건수와 비율이 가장 높은 구간은 ':'저평점 건수가 가장 많은 구간은 ')+span(most)+'입니다. '+stats(most)));
        if(highest!==most)note.append(el('p','저평점 비율이 가장 높은 구간은 '+span(highest)+'입니다. '+stats(highest)));
        overview.append(note);
      }
    }
    sectionTitle(overview,'별점 분포');
    const band=reportElement('div','rp-ratings'),labels=reportElement('div','rp-ratinglabels');
    for(const [label,n,color] of [['1~3점',s.low,'#b65e3a'],['4점',s.rating4,'#6894a5'],['5점',s.rating5,'#167e88']]){
      const bar=el('i');bar.style.backgroundColor=color;bar.style.width=(100*n/s.reviews)+'%';band.append(bar);
      const item=el('span'),swatch=el('i');swatch.style.backgroundColor=color;
      item.append(swatch,el('span',label+' '+number(n)+'건 ('+percent(n,s.reviews)+')'));labels.append(item);}
    overview.append(band,labels);
    detail.append(reportElement('h4','rp-head','불만 표현과 상품별 점검'),reportElement('p','rp-caption',dateRange+' · 전체 리뷰 '+number(s.reviews)+'건'));
    sectionTitle(detail,'불만 표현이 많이 나온 이유');
    detail.append(el('p','표현 규칙에 해당한 리뷰 '+number(s.ruleComplaints)+'건 · 전체의 '+percent(s.ruleComplaints,s.reviews)));
    for(const reason of (s.ruleReasons||[]).slice(0,5)){
      const track=reportElement('span','rp-track'),fill=el('i');fill.style.width=(100*reason.count/s.ruleComplaints)+'%';track.append(fill);
      const row=reportElement('div','rp-reason');row.append(el('span',reason.name),track,el('span',number(reason.count)+'건 · '+percent(reason.count,s.ruleComplaints)));detail.append(row);
    }
    detail.append(reportElement('p','rp-caption','이유별 비율은 불만 표현이 나온 리뷰 중 해당 이유를 언급한 비율입니다. 한 리뷰에 여러 이유가 포함될 수 있습니다.'));
    productTable(detail,'리뷰가 많은 상품',s.products.slice(0,5));
    const risk=s.products.filter(p=>p.low>0).sort((a,b)=>b.low-a.low||b.reviews-a.reviews).slice(0,3);
    productTable(detail,'저평점 리뷰가 많은 상품',risk);
  }
  function prepareReportControls(){
    const section=$('opsReport'),bar=section?.querySelector?.('.ops-controls');
    const intro=panel?.querySelector?.('.sh');
    if(intro&&section.previousElementSibling!==intro)intro.after(section);
    if(bar&&!$('opsReportMode')){
      const wrap=(caption,node)=>{const label=el('label',caption+' ');label.append(node);return label;};
      const mode=el('select');mode.id='opsReportMode';
      mode.add(new Option('리뷰 기간 보고서','period'));mode.add(new Option('업로드 주간 보고서','weekly'));
      const from=el('input'),to=el('input');from.type=to.type='date';from.id='opsPeriodStart';to.id='opsPeriodEnd';
      bar.prepend(wrap('보고서',mode),wrap('시작일',from),wrap('종료일',to));
      const heading=section.querySelector('h3');if(heading)heading.id='opsReportHeading';
    }
    const mode=$('opsReportMode');
    if(!mode||!['period','weekly'].includes(mode.value))return;
    mode.value=reportMode;initializedRange=false;
    mode.onchange=()=>{reportMode=mode.value;paintGroups();};
    const from=$('opsPeriodStart'),to=$('opsPeriodEnd');
    if(chosenRange){from.value=chosenRange.from;to.value=chosenRange.to;initializedRange=true;}
    from.onchange=to.onchange=()=>{chosenRange={from:from.value,to:to.value};initializedRange=true;paintGroups();};
  }
  function paintPeriod(box){
    const service=window.BIBI_PERIOD_REPORT,bounds=service?.bounds();
    const from=$('opsPeriodStart'),to=$('opsPeriodEnd'),print=$('opsPrint');
    print.disabled=true;
    if(!bounds){box.textContent='기준 리뷰를 불러오는 중입니다. 잠시 후 다시 확인해 주세요.';return;}
    if(!initializedRange){
      const clamp=value=>value<bounds.from?bounds.from:value>bounds.to?bounds.to:value;
      from.value=clamp($('d1')?.value||bounds.from);to.value=clamp($('d2')?.value||bounds.to);initializedRange=true;
    }
    if(!from.value||!to.value){box.textContent='보고서의 시작일과 종료일을 모두 선택해 주세요.';return;}
    if(from.value>to.value){box.textContent='시작일을 종료일과 같거나 더 이른 날짜로 선택해 주세요.';return;}
    let summary;
    try{summary=service.summarize(from.value,to.value);}catch{box.textContent='시작일과 종료일의 날짜 형식을 확인해 주세요.';return;}
    if(!summary){box.textContent='해당 기간의 리뷰 집계를 불러오지 못했습니다.';return;}
    if(summary.storageError)box.append(el('p','공유 업로드를 모두 확인할 수 없어 현재 불러온 자료만 표시합니다.'));
    if(!summary.reviews){box.append(el('p','선택한 기간에 작성된 리뷰가 없습니다.'));return;}
    showPeriodDetails(box,summary);print.disabled=false;
  }
  function monday(stamp){
    const date=new Date(stamp);
    date.setUTCDate(date.getUTCDate()-(date.getUTCDay()+6)%7);
    return date.toISOString().slice(0,10);
  }
  function fillReportWeeks(){
    const groups=new Map(), observed=new Set();
    let hasUndatedUpload=false;
    const shared=window.UPL;
    reportSource={files:shared?.files,fileCount:shared?.files?.length,rows:shared?.rows,rowCount:shared?.rows?.size};
    for(const week of operations?.weeks||[])groups.set(week.start,{kind:'model',...week});
    for(const file of window.UPL?.files||[]){
      const stamp=Date.parse(file.upload_at);
      if(!Number.isSafeInteger(file.added)||file.added<=0)continue;
      if(!file.upload_id||!Number.isFinite(stamp)){hasUndatedUpload=true;continue;}
      if(observed.has(file.upload_id))continue;
      observed.add(file.upload_id);
      const start=monday(stamp+9*3600000);
      if(!groups.has(start))groups.set(start,{kind:'receipt',start,files:0,reviews:0});
      const week=groups.get(start);
      if(week.kind==='receipt'){week.files++;week.reviews+=file.added;}
    }
    // Older imports retain review dates and ratings even when their original upload time is unknown.
    if(hasUndatedUpload||!groups.size)for(const row of reviews().values()){
      if(!Number.isFinite(row.t)||Math.abs(row.t)>8640000000000000||!Number.isInteger(row.r)||row.r<1||row.r>5)continue;
      const start=monday(row.t),key='rating:'+start;
      if(!groups.has(key))groups.set(key,{kind:'rating',start,reviews:0,ratings:[0,0,0,0,0]});
      const week=groups.get(key);week.reviews++;week.ratings[row.r-1]++;
    }
    const select=$('opsWeek'),previous=select.value;
    const label=select.closest?.('label')?.firstChild;
    if(label?.nodeType===3)label.nodeValue='보고 주간 ';
    select.setAttribute?.('aria-label','보고 주간');
    select.replaceChildren();reportWeeks=groups;
    const ordered=[...groups].sort(([,a],[,b])=>Number(a.kind==='rating')-Number(b.kind==='rating')||b.start.localeCompare(a.start));
    for(const [key,week] of ordered){
      week.end??=new Date(Date.parse(week.start)+6*dayMs).toISOString().slice(0,10);
      const basis={model:'업로드일 · AI 분석',receipt:'업로드일 · 접수 현황',rating:'작성일 · 별점 요약'}[week.kind];
      select.add(new Option(week.start+' ~ '+week.end+' · '+basis,key));
    }
    if(groups.has(previous))select.value=previous;
  }
  function paintGroups(){
    const file=operations?.files.find(f=>f.id===$('opsFile').value),week=reportWeeks.get($('opsWeek').value);
    $('opsFileNote').textContent=file?groupNote(file):'';topicList($('opsTopics'),file,true);
    const box=$('opsWeekBody');box.replaceChildren();
    const mode=$('opsReportMode')?.value,period=mode==='period';
    if(mode==='weekly'||period){
      const heading=$('opsReportHeading');if(heading)heading.textContent=period?'리뷰 기간 보고서':'업로드 주간 보고서';
      for(const id of ['opsPeriodStart','opsPeriodEnd','opsWeek']){
        const label=$(id)?.closest?.('label');if(label)label.hidden=(id==='opsWeek')===period;
      }
    }
    if(period){paintPeriod(box);return;}
    $('opsPrint').disabled=!week;
    if(!week){
      box.textContent=reportState==='loading'?'주간 보고서를 불러오는 중입니다.':reportState==='error'?
        '분석 결과를 불러오지 못했습니다. 페이지를 새로고침해 주세요.':
        window.UPL?.storageError||'출력할 주간 자료가 없습니다. 신규 리뷰를 업로드하면 보고서를 볼 수 있습니다.';
      return;
    }
    const basis=week.kind==='rating'?'리뷰 작성일 기준 · 업로드 리뷰 별점 요약':'업로드일 기준';
    box.append(el('h4',week.start+' ~ '+week.end+' · '+basis));
    if(week.kind==='rating'){
      box.append(el('p','업로드한 리뷰 '+week.reviews+'건'),el('p',week.ratings.map((n,i)=>(i+1)+'점 '+n+'건').join(' · ')),
        el('p','전체 업로드 리뷰 중 이 주간에 작성된 리뷰의 별점입니다. AI 불만 판정은 포함되지 않습니다.'));
    }else if(week.kind==='receipt'){
      box.append(el('p','접수 파일 '+week.files+'개 · 신규 리뷰 '+week.reviews+'건'),
        el('p','해당 주간의 AI 불만 분석 결과는 아직 제공되지 않습니다.'));
    }else{
      box.append(el('p',groupNote(week)));const topics=el('div');topicList(topics,week,false);box.append(topics);
    }
    if(reportState==='error')box.append(el('p','최신 분석 결과를 불러오지 못해 저장된 업로드 자료를 표시합니다.'));
    if(week.kind==='rating')return;
    const counts=weekEvents?.[week.start];
    box.append(el('h4','이 주에 처리한 검수'),el('p',counts?'요청 '+counts.pending+'건 · 확정 '+counts.confirmed+'건 · 반려 '+counts.rejected+'건 · 분석 반영 '+counts.applied+'건':
      weekEvents?'조회된 검수 처리 기록이 없습니다.':'검수 처리 기록을 확인할 수 없습니다.'));
  }
  async function loadModel(){
    const next=window.BIBI_ANALYSIS?.snapshot||'baseline';
    if(snapshot===next&&operations){
      const shared=window.UPL;
      if(reportSource.files!==shared?.files||reportSource.fileCount!==shared?.files?.length||
          reportSource.rows!==shared?.rows||reportSource.rowCount!==shared?.rows?.size){fillReportWeeks();paintGroups();}
      else if($('opsReportMode')?.value==='period'&&!initializedRange)paintGroups();
      return;
    }
    const seq=++modelRequest;snapshot=next;operations=null;postShards=new Map();reportState='loading';reportWeeks=new Map();
    $('opsClaudeList').replaceChildren();$('opsClaudeMore').hidden=true;$('opsClaudeStatus').textContent='사후 검수 결과를 불러오는 중입니다.';
    const file=$('opsFile'),week=$('opsWeek');file.replaceChildren();week.replaceChildren();paintGroups();
    try{
      const res=await fetch(window.BIBI_ANALYSIS?.assetUrl('mdl.json')||'mdl.json',{credentials:'same-origin'});
      if(!res.ok)throw Error();const data=await res.json();if(seq!==modelRequest||!panel.isConnected)return;
      operations=data.operations?.schema===1?data.operations:{files:[],weeks:[]};
      const names=new Map((window.UPL?.files||[]).map(f=>[f.upload_id,f.name]));
      operations.files.forEach(f=>file.add(new Option(names.get(f.id)||f.uploaded_at.slice(0,10),f.id)));
      reportState='ready';fillReportWeeks();paintGroups();paintPost();
    }catch{if(seq===modelRequest){reportState='error';operations=null;fillReportWeeks();paintGroups();$('opsFileNote').textContent='분석 결과를 불러오지 못했습니다. 화면을 다시 열어 주세요.';$('opsClaudeStatus').textContent='사후 검수 결과를 불러오지 못했습니다.';}}
  }
  function open(){
    if(location.hash!=='#operations')return;
    const next=$('opsPanel');if(!next)return;
    if(panel!==next){panel=next;snapshot=null;operations=null;prepareReportControls();
      $('opsFind').onsubmit=e=>{e.preventDefault();const query=$('opsQuery').value.trim().toLowerCase(),out=$('opsMatches');out.replaceChildren();if(!query)return;
        let n=0;for(const [key,row] of reviews()){if(![key,row.name,row.txt].some(s=>String(s).toLowerCase().includes(query)))continue;
          out.append(button(label(row)+' · '+row.txt.slice(0,45),()=>choose(key)));if(++n===20)break;}
        if(!n)out.textContent='일치하는 업로드 리뷰가 없습니다.';};
      $('opsDecision').onchange=e=>{draft.type=e.target.value;pendingId=null;paintReasons();};
      $('opsAdd').onclick=()=>{if(draft.reasons.length<25){draft.reasons.push({aspect:'quality',quote:''});pendingId=null;paintReasons();}};
      $('opsProposal').onsubmit=propose;$('opsReload').onclick=()=>loadQueue();$('opsState').onchange=()=>loadQueue();$('opsMore').onclick=()=>loadQueue(true);
      $('opsFile').onchange=paintGroups;$('opsWeek').onchange=paintGroups;
      $('opsPrint').onclick=()=>{
        const period=$('opsReportMode')?.value==='period',week=reportWeeks.get($('opsWeek').value);
        const start=period?$('opsPeriodStart').value:week?.start,end=period?$('opsPeriodEnd').value:week?.end;
        if($('opsPrint').disabled||!start||!end)return;
        previousPrintTitle=document.title;
        document.title='비비수산 '+(period?'리뷰 기간 보고서':'업로드 주간 보고서')+' '+start+' ~ '+end;
        document.body.classList.add('ops-print');window.print();
      };
      if(selected)choose(selected);loadQueue();
    }loadModel();
  }
  window.addEventListener('afterprint',()=>{
    document.body.classList.remove('ops-print');
    if(previousPrintTitle!=null){document.title=previousPrintTitle;previousPrintTitle=null;}
  });
  window.addEventListener('hashchange',open);window.addEventListener('bibi:boot',open);
  window.addEventListener('bibi:analysis',()=>{if(location.hash==='#operations'&&panel?.isConnected)loadModel();});
})();

// Review-date report adapter. Reuse the cumulative dashboard's rating and product aggregates.
(() => {
  const dayMs = 86400000;
  let cache;
  function dayNumber(value) {
    if (typeof value !== 'string' || !/^\d{4}-\d{2}-\d{2}$/.test(value)) throw Error('기간에 올바른 날짜를 입력해 주세요.');
    const timestamp = Date.parse(value + 'T00:00:00Z');
    if (!Number.isFinite(timestamp) || new Date(timestamp).toISOString().slice(0,10) !== value) {
      throw Error('달력에 있는 날짜를 입력해 주세요.');
    }
    return timestamp / dayMs;
  }
  function currentData() {
    const uploads = window.UPL;
    if (!uploads || typeof uploads.build !== 'function' || (window.BOOT && !window.__bibiAppInstance)) return null;
    if (cache && cache.uploads === uploads && cache.rows === uploads.rows && cache.size === uploads.rows.size) return cache;
    const data = uploads.build('cum');
    const start = dayNumber(data.start);
    cache = {
      uploads, rows:uploads.rows, size:uploads.rows.size, start,
      from:data.start, to:new Date((start + data.ndays - 1) * dayMs).toISOString().slice(0,10), days:data.ndays,
      categories:data.cats.map(name => data.catDaily[name]), reasons:data.types,
      products:data.prods.map(({id,name,d,n,low,sum}) => ({id,name,d,n,low,sum})),
    };
    return cache;
  }
  function countDays(values, start, end) {
    let count = 0;
    for (let day = start; day <= end; day++) count += values[day];
    return count;
  }
  const isoDay = day => new Date(day * dayMs).toISOString().slice(0,10);
  function aggregatePeriod(data,start,end) {
    const totals={n:0,low:0,r4:0,sum:0,comp:0};
    for(const category of data.categories) {
      for(const key of Object.keys(totals))totals[key]+=countDays(category[key],start,end);
    }
    return totals;
  }
  function calendarTrend(data,start,end) {
    const length=end-start+1;
    const unit=length<=31?'일':length<=120?'주':length<=1096?'월':'년';
    const bins=[];
    for(let day=start;day<=end;day++){
      const absolute=data.start+day, date=isoDay(absolute);
      let bucket=date;
      if(unit==='주')bucket=isoDay(absolute-(new Date(absolute*dayMs).getUTCDay()+6)%7);
      if(unit==='월')bucket=date.slice(0,7);
      if(unit==='년')bucket=date.slice(0,4);
      let bin=bins.at(-1);
      if(!bin||bin.key!==bucket){
        bin={key:bucket,from:date,to:date,reviews:0,low:0,lowRate:null};
        bins.push(bin);
      }
      bin.to=date;
      for(const category of data.categories){bin.reviews+=category.n[day];bin.low+=category.low[day];}
    }
    for(const bin of bins)if(bin.reviews)bin.lowRate=100*bin.low/bin.reviews;
    return {unit,bins};
  }
  function summarize(from, to) {
    const first = dayNumber(from), last = dayNumber(to);
    if (last < first) throw Error('종료일을 시작일 이후로 선택해 주세요.');
    const data = currentData();
    if (!data) return null;
    const start = Math.max(0, first - data.start), end = Math.min(data.days - 1, last - data.start);
    const totals = aggregatePeriod(data,start,end);
    const reasons = data.reasons.map(name => ({name,count:0}));
    for (const category of data.categories) {
      reasons.forEach((reason,i) => { reason.count += countDays(category['t' + i], start, end); });
    }
    const products = [];
    for (const p of data.products) {
      let reviews=0, low=0, sum=0;
      for (let i=0; i < p.d.length; i++) {
        if (p.d[i] < start) continue;
        if (p.d[i] > end) break;
        reviews += p.n[i]; low += p.low[i]; sum += p.sum[i];
      }
      if (reviews) products.push({id:p.id,name:p.name,reviews,low,average:sum/reviews});
    }
    products.sort((a,b) => b.reviews - a.reviews);
    const duration=last-first+1, priorStart=first-duration-data.start;
    let comparison=null;
    if(priorStart>=0 && last<data.start+data.days && !data.uploads.storageError){
      const prior=aggregatePeriod(data,priorStart,start-1);
      comparison={from:isoDay(first-duration),to:isoDay(first-1),reviews:prior.n,low:prior.low,
        average:prior.n?prior.sum/prior.n:null,ruleComplaints:prior.comp};
    }
    return {
      from,to,reviews:totals.n,low:totals.low,rating4:totals.r4,rating5:totals.n-totals.low-totals.r4,
      average:totals.n ? totals.sum/totals.n : null,products,ruleComplaints:totals.comp,
      ruleReasons:reasons.filter(r=>r.count>0).sort((a,b)=>b.count-a.count),
      trend:calendarTrend(data,start,end),comparison,
      coverage:start<=end?{from:isoDay(data.start+start),to:isoDay(data.start+end)}:null,
      storageError:String(data.uploads.storageError||''),
    };
  }
  window.BIBI_PERIOD_REPORT = {
    bounds() {
      const data = currentData();
      return data ? {from:data.from,to:data.to,storageError:String(data.uploads.storageError||'')} : null;
    },
    summarize,
  };
})();
