const script='<script src="/high-complaints-client.js"></script>';
const slug='high-rating-complaints';
const ratingLink='<a href="#'+slug+'" data-v="'+slug+'">';
const ratingLabel='4·5점 AI 불만</a>';
const ratingNavigation=ratingLink+'<span class="ic" aria-hidden="true">★</span>'+ratingLabel;
const link='<a class="btn" href="#'+slug+'">4·5점 AI 불만 보기</a>';
const panel=`  <section class="view" data-view="${slug}" id="hcPanel" hidden>
    <div class="sh"><h2>4·5점 AI 불만 리뷰</h2>
      <div id="hcRatings" class="seg" role="group" aria-label="불만 리뷰 별점">
        <button type="button" class="on" data-stars="all" aria-pressed="true">4·5점 전체</button>
        <button type="button" data-stars="4" aria-pressed="false">4점</button><button type="button" data-stars="5" aria-pressed="false">5점</button>
      </div>
    </div>
    <p id="hcCoverage" class="note"></p>
    <p id="hcStatus" role="status"></p><button id="hcRetry" type="button" class="btn" hidden>다시 불러오기</button>
    <div class="panel"><div class="kwh"><h3>불만 이유별 리뷰 수</h3><strong id="hcTotal" aria-live="polite"></strong></div>
      <p class="note">한 리뷰에서 같은 이유가 반복되면 한 건으로 셉니다. 여러 이유가 있으면 각각에 포함됩니다.</p>
      <div id="hcReasons" role="group" aria-label="원문을 볼 불만 이유"></div>
    </div>
    <div class="panel"><h3 id="hcListTitle">리뷰 원문</h3><p class="note" id="hcListStatus" role="status"></p>
      <div id="hcReviews" class="rvlist"></div><button type="button" class="btn" id="hcMore" hidden>원문 더 보기</button>
    </div>
  </section>
`;
const styles=`
  #hcPanel .panel{margin-top:1rem}#hcStatus:empty,#hcCoverage:empty{display:none}
  #hcReasons{display:flex;flex-wrap:wrap;gap:6px;margin-top:10px}
  #hcReasons .btn{display:inline-flex;align-items:center;gap:.45rem}#hcReasons .btn.on{color:var(--card);background:var(--sea);border-color:var(--sea)}
  #hcReasons .hc-sub span::before{content:"↳ ";color:inherit}
  #hcReviews .hc-original,#hcReviews blockquote{white-space:pre-wrap;overflow-wrap:anywhere}
  #hcReviews .hc-evidence{border-left:2px solid var(--sea);padding-left:.7rem;margin:.65rem 0}
  #hcReviews .hc-evidence strong{font-size:.86em;color:var(--sea)}#hcReviews blockquote{margin:.12rem 0}
  #hcMore{margin-top:.65rem}
`;
function change(text,from,to){
  if(text.split(from).length!==2)throw new Error('Expected one high-rating template anchor '+from);
  return text.replace(from,()=>to);
}
export function highComplaintsTemplate(input) {
  if(input.includes(script))return input.replace(ratingLink+ratingLabel,ratingNavigation);
  let html=input.replaceAll('\r\n','\n');
  html=change(html,'<script src="/keyword-client.js"></script>','<script src="/keyword-client.js"></script>\n'+script);
  html=change(html,'</style>',styles+'\n</style>');
  html=change(html,'  <a href="#cmap" data-v="cmap">','  '+ratingNavigation+'\n  <a href="#cmap" data-v="cmap">');
  const ai='  <section class="view" data-view="ai">';
  html=change(html,ai,panel+'\n'+ai);
  html=change(html,'<h2>리뷰 키워드</h2><div class="tools">','<h2>리뷰 키워드</h2><div class="tools">'+link);
  html=change(html,'<span class="note" id="mdPeriod"></span></div>','<div class="tools"><span class="note" id="mdPeriod"></span>'+link+'</div></div>');
  html=change(html,"'flow','upload','operations'];","'flow','upload','operations','"+slug+"'];");
  html=change(html,' alert:[[',` '${slug}':[['기간','적용','on'],['카테고리','적용','on'],['상품','적용','on']],\n alert:[[`);
  html=change(html,"c=SCOPE[v];$('#scope').hidden=",`c=SCOPE[v];$('#analysisSummary').hidden=(v==='${slug}');$('#scope').hidden=`);
  html=change(html,"$('#metricBasis').textContent=modelOnly?",`$('#metricBasis').textContent=v==='${slug}'?'AI 모델 기준 · 4점 또는 5점을 준 리뷰에서 AI가 불만으로 분류한 문장이 있는 리뷰를 모았습니다.':modelOnly?`);
  const helper=`function renderHighComplaints() {
  if(cur!=='${slug}' || APP_INSTANCE!==window.__bibiAppInstance) return;
  window.BIBI_HIGH_COMPLAINTS?.show({from:d2s(st.a),to:d2s(st.b),category:st.cat==='전체'?null:st.cat,
    product:st.pi<0?null:String(PP[st.pi].id),source:window.UPL?.mode==='only'?'upload':'all',
    uploaded:window.UPL?.rows?.size||0,epoch:APP_INSTANCE});
}
`;
  html=change(html,'function showView(){',helper+'function showView(){');
  html=change(html,"  if(v==='ai')openMdl();","  if(v==='ai')openMdl();\n  renderHighComplaints();");
  html=change(html,'renderBanner();renderCards();renderAlerts();renderKw();','renderBanner();renderCards();renderAlerts();renderKw();renderHighComplaints();');
  html=change(html,"addEventListener('hashchange',showView);","addEventListener('hashchange',showView);\naddEventListener('bibi:analysis',renderHighComplaints);");
  return html;
}
