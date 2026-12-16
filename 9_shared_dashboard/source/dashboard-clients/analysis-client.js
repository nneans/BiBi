(function(){
  'use strict';
  let state=null,running=false,snapshot='baseline',error='';
  const phases={prepare:'분석 준비',download:'미분석 리뷰 불러오기',analyse:'상품별 모델 분석',maps:'불만 리뷰 지도 생성',keywords:'키워드 갱신',export:'결과 정리',publish:'대시보드 반영'};
  const statusTitles={disconnected:'AI 분석 PC 미연결',failed:'AI 분석 중단 · 다음 실행에서 재시도',waiting:'AI 분석 대기',waiting_claude:'Claude 응답 대기',complete:'AI 분석 반영 완료'};
  function displayDate(date){
    if(typeof date!=='string'||!Number.isFinite(Date.parse(date)))return '';
    return new Date(date).toLocaleString('ko-KR',{timeZone:'Asia/Seoul'});
  }
  function uploadProgress(file){
    const receipt=window.BIBI_SHARED?.uploadReceipt?.(file);
    const date=displayDate(receipt?.date);
    const result=(kind,label,published='')=>({kind,label,date,published});
    if(file?.added===0)return result('not_needed','새 리뷰 없음');
    if(!receipt)return result('unknown','분석 기록 없음');
    if(!Number.isSafeInteger(state?.revision)||state.revision<receipt.revision)
      return result('validated','저장 완료 · 분석 상태 확인 중');
    if(Number.isSafeInteger(state.processed_revision)&&state.processed_revision>=receipt.revision)
      return result('published','AI 반영 완료',displayDate(state.upload_published?.[receipt.id]));
    if(state.state==='running'&&Number.isSafeInteger(state.running_revision)&&state.running_revision>=receipt.revision)
      return result('processing','AI 분석 중');
    const waiting=state.claude_waiting_revision??(state.state==='waiting_claude'?state.revision:null);
    if((state.state==='waiting'||state.state==='waiting_claude')&&Number.isSafeInteger(waiting)&&waiting>=receipt.revision)
      return result('waiting_claude','Claude 응답 대기');
    return result('pending',state.state==='disconnected'?'분석 PC 연결 대기':'AI 분석 대기');
  }
  function paint(){
    const box=document.getElementById('analysisSummary');if(!box)return;
    box.replaceChildren();
    const title=document.createElement('strong'),note=document.createElement('span');
    note.className='note';note.style.marginLeft='12px';
    if(!state){title.textContent='AI 분석 상태 확인';note.textContent=error||'불러오는 중…';}
    else{
      const n=Number(state.pending||0).toLocaleString('ko-KR');
      title.textContent=state.state==='running'?'AI '+(phases[state.phase]||'분석 중'):(statusTitles[state.state]||'AI 분석 상태 확인');
      const progress=state.state==='running'&&state.total>0?' · '+state.done+'/'+state.total:'';
      const pending=state.revision>state.processed_revision?' · 분석 대기 '+n+'건':'';
      const last=state.last_success?'마지막 반영 '+displayDate(state.last_success):'기존 분석 결과를 표시 중';
      note.textContent=last+pending+progress+(state.state==='disconnected'?' · 등록된 분석 PC가 연결되면 처리합니다.':'');
      if(state.state==='waiting_claude')note.textContent+=' · 응답을 확인한 뒤 분석을 이어갑니다.';
      if(error)note.textContent+=' · '+error;
    }
    const button=document.createElement('button');button.className='btn';button.type='button';button.textContent='분석 상태 새로고침';button.style.marginLeft='12px';button.onclick=()=>refresh(false);
    box.append(title,note,button);
  }
  async function refresh(initial){
    if(running)return;running=true;
    try{
      const response=await fetch('/api/analysis/status',{credentials:'same-origin',cache:'no-store',signal:AbortSignal.timeout(15000)});
      if(!response.ok)throw Error(response.status===401?'비밀번호를 입력한 뒤 새로고침해 주세요.':'분석 상태를 불러오지 못했습니다.');
      state=await response.json();error='';
      const next=state.live_run||'baseline';
      if(initial)snapshot=next;
      else if(next!==snapshot&&window.UPL&&!UPL.busy){snapshot=next;UPL.apply(UPL.mode,true);}
    }catch(e){error=e.message;}
    finally{running=false;paint();window.dispatchEvent(new Event('bibi:analysis'));}
  }
  window.BIBI_ANALYSIS={
    ready:null,refresh:()=>refresh(false),paint,uploadProgress,
    assetUrl(p){return /^(mdl|asp)\.json$|^(m|mk|fl)\/s[0-9]{2,4}\.json$/.test(p)?p+'?ai_run='+encodeURIComponent(snapshot):p;},
    get snapshot(){return snapshot;},get status(){return state;}
  };
  BIBI_ANALYSIS.ready=refresh(true);
  window.addEventListener('bibi:boot',paint);
  window.addEventListener('focus',()=>refresh(false));
  setInterval(()=>{if(!document.hidden)refresh(false)},30000);
})();
