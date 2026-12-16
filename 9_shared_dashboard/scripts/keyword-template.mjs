const asset = '<script src="/keyword-client.js"></script>';

const keywordPanel = `  <section class="view" data-view="keywords">
    <div class="sh"><h2>리뷰 키워드</h2><div class="tools">
      <div class="seg" id="kwView" aria-label="보기 방식"><button type="button" data-v="table" class="on">표</button><button type="button" data-v="cloud">워드클라우드</button></div>
      <div class="seg" id="kwTop" aria-label="표시할 키워드 수"><button type="button" data-v="15" class="on">15개</button><button type="button" data-v="30">30개</button></div>
    </div></div>
    <div class="seg" id="kwRating" role="group" aria-label="키워드 별점">
      <button type="button" data-v="all" aria-pressed="true" class="on">전체 별점</button>
      ${[1,2,3,4,5].map(rating=>`<button type="button" data-v="${rating}" aria-pressed="false">${rating}점</button>`).join('')}
    </div>
    <p class="note">전체 별점은 1~5점 리뷰를 모두 포함합니다. 같은 리뷰에서 비슷한 표현을 여러 번 써도 키워드당 한 건으로 셉니다. 키워드를 누르면 원문이 열립니다.</p>
    <p class="note" id="kwRange">월 단위 집계</p>
    <p class="note" id="kwRankStatus" role="status">공용 대시보드에서 키워드와 리뷰 원문을 확인할 수 있습니다.</p>
    <button type="button" class="btn" id="kwRankRetry" hidden>키워드 다시 불러오기</button>
    <div class="panel">
      <div class="kwh"><h3 id="kwListTitle">전체 별점 키워드</h3><span class="note" id="kwReviewCount" role="status"></span></div>
      <div class="kwl p" id="kwList"></div>
    </div>
    <div class="panel" id="kwEv" hidden style="margin-top:14px">
      <div class="kwh"><h3 id="kwEvT" tabindex="-1"></h3><button type="button" class="btn" id="kwEvX" aria-label="원문 닫기">닫기</button></div>
      <p class="note" id="kwEvN" role="status"></p><div class="rvlist" id="kwEvL"></div>
      <button type="button" class="btn" id="kwMore" hidden>원문 더 보기</button>
    </div>
  </section>

`;

const keywordBootstrap = `let KWTOP={cohort:'전체 별점',labels:[]},kwScopeKey;
function renderKw(){
  if(!window.UPL?.sharedMode||!window.BIBI_KEYWORDS)return;
  const month=d=>d2s(d).slice(0,7),from=month(st.a),to=month(st.b);
  const monthIndex=value=>Number(value.slice(0,4))*12+Number(value.slice(5,7))-1;
  const monthName=value=>Math.floor(value/12)+'-'+String(value%12+1).padStart(2,'0');
  const start=monthIndex(from),end=monthIndex(to),previousStart=start-(end-start+1);
  const product=st.pi>=0?PP[st.pi]:null;
  const scope={from,to,category:st.cat==='전체'?null:st.cat,
    product:product?.id,productName:product?pname(product):null,
    source:UPL.mode==='only'?'upload':null,epoch:APP_INSTANCE};
  if(previousStart>=monthIndex(month(0))){
    scope.previousFrom=monthName(previousStart);
    scope.previousTo=monthName(start-1);
  }
  const key=JSON.stringify(scope);
  if(key!==kwScopeKey){kwScopeKey=key;KWTOP={cohort:'전체 별점',labels:[]}}
  if(cur!=='keywords'&&cur!=='insight')return;
  window.BIBI_KEYWORDS.setScope(scope,summary=>{
    if(APP_INSTANCE!==window.__bibiAppInstance||key!==kwScopeKey)return;
    KWTOP=summary;
    if(cur==='insight')renderInsight();
  });
}
`;

const quantityHelpers = `const quantityLabel='크기·중량·수량';
function quantitySubtypeNote(pid,side){
  const data=ASP?.quantity_subtypes,counts=data?.p?.[pid];
  if(!counts)return '';
  const labels={size:'크기',weight:'중량',count:'수량'},detail=[];
  for(const [key,label] of Object.entries(labels)){
    const values=counts[key];
    if(!Array.isArray(values)||values.length!==2||!values.every(value=>Number.isSafeInteger(value)&&value>=0))continue;
    const [negative,positive]=values;
    const value=side==='neg'?'불만 '+fmt(negative)+'건':side==='pos'?'칭찬 '+fmt(positive)+'건':
      '불만 '+fmt(negative)+'건 / 칭찬 '+fmt(positive)+'건';
    detail.push(label+' '+value);
  }
  return detail.length?'<small class="note kw-quantity-note">근거 확인 구매 · '+detail.join(' · ')+'</small>':'';
}
function quantityCoverageNote(){
  return ASP?.quantity_subtypes?.coverage?.kind==='partial'?' · 원문 근거를 확인할 수 있는 상품의 세부 유형만 표시합니다.':'';
}
function quantityDetail(pid){
  const index=ASP?.aspects?.findIndex(aspect=>aspect[0]==='quantity');
  const opinion=ASP?.p?.[pid]?.a?.[index];
  if(!opinion||!opinion[0]&&!opinion[1])return '';
  return '<p><b>'+quantityLabel+'</b> · 칭찬 '+fmt(opinion[0])+'건 · 불만 '+fmt(opinion[1])+'건'+
    quantitySubtypeNote(pid)+quantityCoverageNote()+'</p>';
}
`;

function replaceOne(text, anchor, before, after) {
  const start = text.indexOf(anchor);
  if (start < 0 || text.indexOf(anchor,start+anchor.length) >= 0) throw new Error('Expected one keyword template anchor '+anchor);
  return text.slice(0,start) + before + anchor + after + text.slice(start+anchor.length);
}

function replaceRange(text, start, end, content) {
  const a = text.indexOf(start), b = text.indexOf(end,a+start.length);
  if (a < 0 || b < 0) throw new Error('Missing keyword template range '+start);
  return text.slice(0,a) + content + text.slice(b);
}

function editLine(text, marker, transform) {
  const start = text.indexOf(marker);
  if (start < 0 || text.indexOf(marker,start+marker.length) >= 0) throw new Error('Expected one keyword template line '+marker);
  const a = text.lastIndexOf('\n',start)+1;
  const end = text.indexOf('\n',start);
  const line = text.slice(a,end);
  const newLine = transform(line);
  if (line === newLine) throw new Error('Keyword template line was not updated '+marker);
  return text.slice(0,a) + newLine + text.slice(end);
}

export function keywordTemplate(html) {
  if (html.includes(asset)) return html;
  let text = html.replace(/\r\n/g,'\n');
  text = replaceRange(text,'  <section class="view" data-view="keywords">','  <section class="view" data-view="category">',keywordPanel);
  text = replaceRange(text,'const KWSTOP=','// categories',keywordBootstrap);
  text = replaceOne(text,'<script src="/metrics.js"></script>',asset+'\n','');
  text = replaceOne(text,'</style>',
    '#kwRating{max-width:100%;flex-wrap:wrap}#kwEv #kwMore{margin-top:10px}.kw-quantity-note{display:block;margin-top:4px}#kwRange:empty,#kwRankStatus:empty{display:none}[data-view="keywords"] .kr,[data-view="keywords"] .kwl .hd{grid-template-columns:22px minmax(68px,1.1fr) minmax(12px,2fr) 62px 52px;gap:6px}[data-view="keywords"] .kr .w{white-space:normal;overflow-wrap:anywhere}\n','');
  text = editLine(text,'keywords:[',line=>line.replace("['상품','카테고리 기준','']","['상품','적용','on']"));
  text = editLine(text,"if(v==='season')renderSeason();",line=>line+"if(v==='keywords'||v==='insight')renderKw();if(v==='insight')renderInsight();");
  text = editLine(text,"const kp=KWTOP.p.slice(0,5)",()=>'    const kp=KWTOP.labels.slice(0,5);');
  text = editLine(text,"if(kp.length)L.push",()=>'    if(kp.length)L.push(KWTOP.cohort+" 리뷰의 주요 키워드는 "+kp.map(esc).join(", ")+"입니다.");');
  text = editLine(text,"const kp=KWTOP.p.slice(0,3)",()=>'  const kp=KWTOP.labels.slice(0,3).map(esc).join(", ");');
  text = editLine(text,'5점 리뷰에 가장 많이 나온 말은',()=>'   [`광고·상세페이지 문구는 고객의 말로`,kp ? KWTOP.cohort+" 리뷰에 자주 나온 말은 "+kp+"입니다. 키워드를 눌러 고객이 어떤 뜻으로 썼는지 확인하세요." : "키워드 화면에서 고객이 쓴 표현과 리뷰 원문을 확인하세요.","마케팅"],');
  text = editLine(text,'[현재 키워드]',()=>'  if(KWTOP.labels.length)L.push("[현재 키워드] "+KWTOP.cohort+" 리뷰 주요 키워드 "+KWTOP.labels.slice(0,15).join(", "));');
  text = editLine(text,'- 키워드:',()=>' - 키워드: 1~5점 전체 또는 선택한 별점의 리뷰에서 비슷한 표현을 묶어 리뷰당 한 번씩 집계. 월·카테고리·상품 선택 적용, 15/30개, 키워드를 누르면 해당 범위의 원문을 최신순으로 조회.');
  text = replaceOne(text,'const aspReady=',quantityHelpers,'');
  text = editLine(text,"const aspReady=xload('asp.json')",line=>line.replace('ASP=d;onAsp()',
    "d.aspects=d.aspects.map(a=>a[0]==='quantity'?[a[0],quantityLabel,...a.slice(2)]:a);window.BIBI_ASPECTS?.setLabels(d.aspects);ASP=d;onAsp()"));
  text = editLine(text,"if(cur==='detail')renderDetailHead();",line=>line.replace('renderDetailHead();','{renderDetailHead();renderDetailAI(PP[st.prod])}'));
  text = editLine(text,'data-model-detail="${p.id}"',line=>line.replace('</ul><a','</ul>${quantityDetail(p.id)}<a'));
  text = editLine(text,"$('#asDef').innerHTML=",line=>line+'\n  if(A[0]===\'quantity\')$(\'#asDef\').append(document.createTextNode(\' · 근거가 확인된 구매만 세부 유형에 집계하며, 한 구매가 여러 유형에 포함될 수 있습니다.\'+quantityCoverageNote()));');
  text = editLine(text,'const row=(r,i)=>`<button class="asr',
    line=>line.replace('</small>${r.txt','</small>${A[0]===\'quantity\'?quantitySubtypeNote(r.pid,AS.side):\'\'}${r.txt'));
  text = editLine(text,"$('#mdAsp').innerHTML=",line=>line.replace('</span><span class="bar">',
    '${ASP.aspects[a[0]][0]===\'quantity\'?quantitySubtypeNote(pid,\'neg\'):\'\'}</span><span class="bar">'));
  return text.replaceAll('총량·크기','크기·중량·수량');
}
