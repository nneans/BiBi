import fs from 'node:fs';
import path from 'node:path';
const root=path.resolve(import.meta.dirname,'..'),file=path.join(root,'source/소스코드/template.html');
let t=fs.readFileSync(file,'utf8');
function once(a,b){if(t.split(a).length!==2)throw Error('Missing/duplicate '+a.slice(0,80));t=t.replace(a,()=>b);}
once('<p class="note" id="metricBasis"></p>','<p class="note" id="metricBasis"></p><div class="panel" id="analysisSummary" role="status" aria-live="polite" style="margin-bottom:16px;font-size:13px"></div>');
once("const xload=p=>XF[p]||(XF[p]=fetch(p).then(r=>{if(!r.ok)throw new Error(r.status);return r.json()}).catch(e=>{delete XF[p];throw e}));","const xload=p=>XF[p]||(XF[p]=fetch(window.BIBI_ANALYSIS?BIBI_ANALYSIS.assetUrl(p):p).then(r=>{if(!r.ok){if(r.status===409)window.BIBI_ANALYSIS?.refresh();throw new Error(r.status)}return r.json()}).catch(e=>{delete XF[p];throw e}));");
once('BiBi 최종 모델 · 539개 상품 전체','BiBi 최종 모델 · <span id="mdProductCount">539</span>개 상품');
once("MD.d=d;Object.entries(d.p)","MD.d=d;$('#mdProductCount').textContent=Object.keys(d.p).length;Object.entries(d.p)");
t=t.replaceAll('고정 분석 기간','마지막 분석 완료 기준').replaceAll('고정 분석 결과','마지막 완료된 분석 결과').replaceAll('고정 분석','완료된 분석').replaceAll('고정3개월','최근 완료 3개월');
t=t.replaceAll('상단 날짜 선택·새 업로드로 바뀌지 않는 완료된 분석','상단 날짜 선택과 무관 · 새 업로드는 분석 완료 후 반영');
t=t.replaceAll('상단 날짜나 새 업로드와 무관. 실제 새 문장 모델 추론 기능은 제공하지 않음.','상단 날짜와 무관. 새 업로드는 지정한 분석 PC의 일일 작업이 완료되면 반영됨. 분석 PC 연결·대기·진행 상황을 상태 표시에서 확인.');
t=t.replaceAll('새 업로드는 모델로 재분석하기 전까지 반영되지 않습니다.','새 업로드는 지정한 분석 PC의 하루 한 번 작업이 완료되면 반영됩니다.');
const old='AI 모델 분석·불만 리뷰 지도·속성별 비교·분석 과정은 BiBi 모델이 미리 분석해 둔 결과(<span id="curRange"></span> 기준)라 올린 파일로는 바뀌지 않습니다. 새 리뷰까지 모델로 다시 분석하려면 BiBi 서버(<code>8_dashboard/update.py</code>)에서 돌린 결과를 받아 넣어야 합니다.';
once(old,'AI 모델·불만 리뷰 지도·속성 비교는 마지막 완료된 분석 결과입니다. 새 리뷰는 저장 즉시 별점 지표에 반영되고, AI 결과는 지정한 분석 PC에서 Windows 로그인 후 하루 한 번 처리한 뒤 함께 갱신됩니다. PC가 꺼져 있으면 대기하고, 중간에 꺼져도 다음 실행 때 완료한 상품부터 이어갑니다. 현재 분석 PC는 미연결 상태입니다. 기본 집계 기간: <span id="curRange"></span>.');
fs.writeFileSync(file,t);
for(const f of [file,path.join(root,'source/소스코드/boot18.js')]){
  let s=fs.readFileSync(f,'utf8');
  s=s.replace("ac=new AbortController();window.__appStop=null;new Function('DATA',code)(D)};","ac=new AbortController();window.__appStop=null;new Function('DATA',code)(D);window.dispatchEvent(new Event('bibi:boot'))};");
  s=s.replace("window.BOOT(UPL.stat().after?UPL.build('cum'):BASE);","if(window.BIBI_ANALYSIS)await BIBI_ANALYSIS.ready;\nwindow.BOOT(UPL.stat().after?UPL.build('cum'):BASE);");
  // Save decoded original text before whitespace normalization for real Kiwi segmentation.
  const before="txt=String(row[I.txt]||'').replace(/&amp;/g,'&')";
  s=s.replace(before,"raw_txt=String(row[I.txt]||'').replace(/&amp;/g,'&')");
  s=s.replace(".replace(/&#39;/g,\"'\").replace(/\\s+/g,' ').trim(),nm=",".replace(/&#39;/g,\"'\"),txt=raw_txt.replace(/\\s+/g,' ').trim(),nm=");
  s=s.replace("rows.set(key,{pid,name:nm,r,txt,t,m1:","rows.set(key,{pid,name:nm,r,txt,t,raw_txt,review_id:I.id>=0?String(row[I.id]||'').trim():'',related_review_id:I.rel>=0?String(row[I.rel]||'').trim():'',m1:");
  fs.writeFileSync(f,s);
}
console.log('Prepared analysis status, pinned snapshots and lossless review linkage.');
