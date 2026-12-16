// Only newly authored operations UI. The existing template remains the render input.
const operationsLink = '<a href="#operations" data-v="operations">';
const operationsLabel = '업로드 분석·검수함</a>';
const operationsNavigation = operationsLink + '<span class="ic" aria-hidden="true">✓</span>' + operationsLabel;
const changes = [
  {
    "mode": "before",
    "anchor": "</style>",
    "lines": [
      "#opsPanel .panel{margin-bottom:1rem}#opsPanel .btn,#opsPanel select,#opsPanel input{margin:.25rem 0}#opsPanel input,#opsPanel select{max-width:100%;padding:.4rem;color:var(--fg);background:var(--card);border:1px solid var(--line);border-radius:6px}#opsPanel blockquote{white-space:pre-wrap;overflow-wrap:anywhere;border-left:3px solid var(--sea);margin:1rem 0;padding:.5rem 1rem}#opsPanel details,#opsQueue article{padding:.65rem 0;border-bottom:1px solid var(--line)}#opsPanel .ops-controls,#opsReasons>div{display:flex;gap:.5rem;align-items:center;flex-wrap:wrap}#opsPanel fieldset{margin:.75rem 0;border:1px solid var(--line)}",
      "@media print{body.ops-print header,body.ops-print nav,body.ops-print footer,body.ops-print .crumbbar,body.ops-print #scope,body.ops-print #metricBasis,body.ops-print #analysisSummary,body.ops-print section:not(#opsPanel),body.ops-print #opsPanel>:not(#opsReport),body.ops-print #opsReport .ops-controls,body.ops-print #botBtn,body.ops-print #bot,body.ops-print .toast{display:none!important}body.ops-print #opsReport{color:#111;background:white;box-shadow:none;border:0}}"
    ]
  },
  {
    "mode": "before",
    "anchor": "</div></nav>",
    "lines": [
      '  ' + operationsNavigation
    ]
  },
  {
    "mode": "before",
    "anchor": "  <section class=\"view\" data-view=\"upload\">",
    "lines": [
      "  <section class=\"view\" data-view=\"operations\" id=\"opsPanel\" hidden>",
      "    <div class=\"sh\"><h2>업로드 분석·검수함</h2></div>",
      "    <div class=\"panel\"><h3>새로 반영된 불만</h3>",
      "      <label>업로드 파일 <select id=\"opsFile\"></select></label><p id=\"opsFileNote\" role=\"status\"></p><div id=\"opsTopics\"></div>",
      "    </div>",
      "    <div class=\"panel\"><h3>리뷰 검수 요청</h3>",
      "      <form id=\"opsFind\"><label>리뷰글번호·상품명·본문 <input id=\"opsQuery\" required></label> <button class=\"btn\">리뷰 찾기</button></form><div id=\"opsMatches\"></div>",
      "      <form id=\"opsProposal\" hidden><h4 id=\"opsTitle\"></h4><blockquote id=\"opsRaw\"></blockquote>",
      "        <label>정정 내용 <select id=\"opsDecision\"><option value=\"dismiss\">불만 아님</option><option value=\"missed\">불만 누락</option><option value=\"correct\">불만 이유 수정</option></select></label>",
      "        <fieldset id=\"opsEvidence\" hidden><legend>확정할 불만 이유와 원문 근거</legend><p>유지할 이유까지 모두 추가해 주세요. 근거는 위 원문에서 한 번만 나오는 구절을 복사합니다. 해당하면 크기, 중량, 수량을 각각 선택할 수 있습니다.</p><div id=\"opsReasons\"></div><button class=\"btn\" type=\"button\" id=\"opsAdd\">이유 추가</button></fieldset>",
      "        <button class=\"btn\">검수 요청 저장</button></form><p id=\"opsMsg\" role=\"status\"></p>",
      "    </div>",
      "    <div class=\"panel\"><h3>검수함</h3><div class=\"ops-controls\">",
      "      <label>진행 상태 <select id=\"opsState\"><option value=\"pending\">확정 대기</option><option value=\"confirmed\">재분류 대기</option><option value=\"applied\">반영 완료</option><option value=\"rejected\">반려</option></select></label>",
      "      <button class=\"btn\" id=\"opsReload\" type=\"button\">목록 새로고침</button></div>",
      "      <div id=\"opsQueue\" aria-live=\"polite\"></div><button class=\"btn\" type=\"button\" id=\"opsMore\" hidden>더 보기</button>",
      "    </div>",
      "    <div class=\"panel\" id=\"opsReport\"><h3>주간 리뷰 보고서</h3><div class=\"ops-controls\"><label>업로드 주간 <select id=\"opsWeek\"></select></label>",
      "      <button class=\"btn\" id=\"opsPrint\" type=\"button\" disabled>인쇄·PDF 저장</button></div><div id=\"opsWeekBody\"></div></div>",
      "  </section>"
    ]
  },
  {
    "mode": "replace",
    "anchor": "    <p class=\"note\">파일을 올릴 때마다 여기에 쌓입니다",
    "lines": [
      "    <p class=\"note\">공용 대시보드에서는 저장한 리뷰와 파일 목록을 모든 PC에서 확인할 수 있습니다. ‘서버 새로고침’으로 최신 목록을 불러옵니다. 로컬 대시보드의 리뷰는 이 브라우저에 저장되며, ‘리뷰 백업 내보내기’로 받은 JSON 파일을 공용 대시보드에 올려 옮길 수 있습니다. AI 모델·불만 리뷰 지도·속성 비교는 마지막 완료 결과를 표시합니다. 새 파일의 AI 반영 여부는 위 표에서 확인할 수 있습니다. 기본 집계 기간 <span id=\"curRange\"></span></p>"
    ]
  },
  {
    "mode": "after",
    "anchor": "<script src=\"/metrics.js\"></script>",
    "lines": [
      "<script src=\"/operations-client.js\"></script>"
    ]
  },
  {
    "mode": "replace",
    "anchor": "  $('#upFiles').innerHTML=U.files.length?",
    "lines": [
      "  const progress=U.sharedMode?window.BIBI_ANALYSIS?.uploadProgress:null;",
      "  const progressCells=file=>{",
      "    const {kind,label,date,published}=progress(file);",
      "    const tone=kind==='published'?'ok':kind==='pending'||kind==='waiting_claude'?'watch':'';",
      "    return `<td class=\"num\">${esc(date||'–')}</td><td><span class=\"pill ${tone}\" style=\"font-size:14px\">${esc(label)}</span>${published?`<div class=\"note\">${esc(published)} 반영</div>`:''}</td>`;",
      "  };",
      "  $('#upFiles').innerHTML=U.files.length?`<div class=\"tbl\"><table><thead><tr><th>올린 파일</th><th>행</th><th>저장</th><th>중복 제외</th><th>리뷰 기간</th>${progress?'<th>업로드 시각</th><th>AI 분석 상태</th>':''}</tr></thead><tbody>${U.files.map(f=>`<tr><td class=\"nm\">${esc(f.name)}</td><td class=\"num\">${fmt(f.rows)}</td><td class=\"num\">${fmt(f.added)}</td><td class=\"num\">${fmt(f.dup)}</td><td class=\"num\">${f.first?dot(f.first)+'~'+dot(f.last):'–'}</td>${progress?progressCells(f):''}</tr>`).join('')}</tbody></table></div>`:'';"
    ]
  },
  {
    "mode": "after",
    "anchor": "upPaint();",
    "lines": [
      "if(window.UPL?.sharedMode)window.addEventListener('bibi:analysis',upPaint);"
    ]
  },
  {
    "mode": "replace",
    "anchor": "const VIEWS=['home','alert',",
    "lines": [
      "const VIEWS=['home','alert','keywords','category','season','ai','cmap','aspects','detail','insight','flow','upload','operations'];"
    ]
  },
  {
    "mode": "replace",
    "anchor": "function renderScope(){const v=VIEWS.includes(",
    "lines": [
      "function renderScope(){const v=VIEWS.includes(location.hash.slice(1))?location.hash.slice(1):'home',c=SCOPE[v];$('#scope').hidden=!c;if(!c){$('#metricBasis').textContent='';return}"
    ]
  }
];

function postReviewPanel(html) {
  html=html.replace('@media print{body.ops-print header,','@media print{body.ops-print .util,body.ops-print #bibiChatOpen,body.ops-print #bibiChat,body.ops-print header,');
  if(html.includes('id="opsClaudeList"'))return html;
  const anchor='<div class="panel"><h3>리뷰 검수 요청</h3>';
  if(!html.includes(anchor))throw Error('Missing operations review form');
  return html.replace(anchor,`<div class="panel"><h3>Claude 사후 검수</h3>
      <p class="note">모델과 Claude의 불만 이유가 다르거나 판단을 보류한 리뷰입니다. 원문과 근거를 확인한 뒤 검수 요청을 작성하세요.</p>
      <p id="opsClaudeStatus" role="status"></p><div id="opsClaudeList"></div><button type="button" class="btn" id="opsClaudeMore" hidden>더 보기</button>
    </div>
    ${anchor}`).replace('<select id="opsDecision">','<select id="opsDecision" required><option value="" disabled>판정 선택</option>');
}

export function operationsTemplate(template) {
  if (template.includes('id="opsPanel"')) {
    return postReviewPanel(template.replace(operationsLink + operationsLabel, operationsNavigation)
      .replace(/<label\b[^>]*>[^<]*<input\b[^>]*\bid=(["'])opsKey\1[^>]*>\s*<\/label>/g, '')
      .replace('근거는 위 원문에서 한 번만 나오는 구절을 복사합니다.</p>',
               '근거는 위 원문에서 한 번만 나오는 구절을 복사합니다. 해당하면 크기, 중량, 수량을 각각 선택할 수 있습니다.</p>'));
  }
  const output = template.split(/\r?\n/);
  for (const { mode, anchor, lines } of changes) {
    const matches = output.flatMap((line, index) => {
      return (mode === 'replace' ? line.startsWith(anchor) : line === anchor) ? [index] : [];
    });
    if (matches.length !== 1) throw new Error('Expected one operations template anchor: ' + anchor);
    const [index] = matches;
    output.splice(index + (mode === 'after' ? 1 : 0), mode === 'replace' ? 1 : 0, ...lines);
  }
  return postReviewPanel(output.join('\n'));
}
