(function(){
  'use strict';
  let snapshot=null,syncing=false,inFlight=null;
  async function api(path,body){
    const response=await fetch('/api/shared/'+path,{method:body===undefined?'GET':'POST',credentials:'same-origin',cache:'no-store',headers:body===undefined?{}:{'Content-Type':'application/json'},body:body===undefined?undefined:JSON.stringify(body),signal:AbortSignal.timeout(50000)});
    const result=await response.json().catch(()=>null);
    if(!response.ok){const error=new Error(result&&result.error||'공유 저장소에 연결하지 못했습니다.');error.status=response.status;error.code=result&&result.code;throw error}
    if(result===null)throw new Error('공유 저장소의 응답을 확인할 수 없습니다.');
    return result;
  }
  const natural=n=>Number.isSafeInteger(n)&&n>=0;
  const invalid=()=>new Error('공유 리뷰 데이터 형식을 확인할 수 없습니다.');
  function changed(){const error=new Error('공유 데이터가 변경되었습니다. 다시 불러와 주세요.');error.status=409;return error}
  function stamp(value){
    if(!value||!natural(value.revision))throw invalid();
    const delta=value.delta_version===1;
    if(delta&&(!natural(value.generation)||!natural(value.history_revision)||!natural(value.count)))throw invalid();
    const baseline=value.baseline_index??null;
    if(baseline!==null&&(typeof baseline!=='string'||!/^[a-f0-9]{64}$/.test(baseline)))throw invalid();
    return {revision:value.revision,generation:delta?value.generation:null,
      history:delta?value.history_revision:null,count:natural(value.count)?value.count:null,baseline,delta};
  }
  function sameStamp(a,b){
    return a.revision===b.revision&&a.generation===b.generation&&a.history===b.history&&
      a.count===b.count&&a.baseline===b.baseline&&a.delta===b.delta;
  }
  function matchesSnapshot(remote){
    return snapshot&&sameStamp(snapshot,{...remote,count:snapshot.delta?remote.count:snapshot.count});
  }
  function validFiles(files){
    return Array.isArray(files)&&files.every(file=>file&&typeof file.name==='string'&&
      ['rows','added','dup','bad','hidden','after'].every(key=>Number.isFinite(file[key])&&file[key]>=0));
  }
  function uploadReceipt(file){
    if(!file||typeof file.upload_id!=='string'||!/^[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}$/i.test(file.upload_id)||
      typeof file.upload_at!=='string'||!/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})$/.test(file.upload_at)||
      !Number.isFinite(Date.parse(file.upload_at))||!natural(file.added))return null;
    const revision=file.analysis_revision;
    if(file.added===0?revision!==null:!natural(revision)||revision===0)return null;
    return {id:file.upload_id,date:file.upload_at,revision};
  }
  function collectRows(output,rows){
    if(!Array.isArray(rows))throw invalid();
    for(const entry of rows){
      if(!Array.isArray(entry)||entry.length!==2||typeof entry[0]!=='string'||output.has(entry[0]))throw invalid();
      const [key,row]=entry;
      if(!row||typeof row.pid!=='string'||typeof row.name!=='string'||typeof row.txt!=='string'||
        !Number.isFinite(row.t)||Math.abs(row.t)>8640000000000000||!Number.isInteger(row.r)||row.r<1||row.r>5)throw invalid();
      output.set(key,row);
    }
  }
  function pagePath(route,fields){
    const params=new URLSearchParams();
    for(const [key,value] of Object.entries(fields))if(value!==null)params.set(key,String(value));
    return route+'?'+params;
  }
  function nextCursor(value,previous,since,target){
    if(value===null||value===undefined||value==='')return '';
    if(typeof value!=='string')throw invalid();
    if(since===null){
      if(!/^[a-f0-9]{64}$/.test(value)||value<=previous)throw invalid();
    }else{
      const parts=/^(\d{1,16}):([a-f0-9]{64})$/.exec(value),prior=previous.split(':');
      if(!parts||!natural(Number(parts[1]))||Number(parts[1])<=since||Number(parts[1])>target||
        (previous&&(Number(parts[1])<Number(prior[0])||Number(parts[1])===Number(prior[0])&&parts[2]<=prior[1])))throw invalid();
    }
    return value;
  }
  async function full(){
    let cursor='',target=null,files=null;
    const rows=new Map();
    do{
      const page=await api(pagePath('page',{cursor,revision:target?.revision??null}));
      const version=stamp(page);
      if(target&&!sameStamp(target,version))throw changed();
      target=version;
      collectRows(rows,page.rows);
      if(!cursor){if(!validFiles(page.files))throw invalid();files=page.files}
      cursor=nextCursor(page.next_cursor,cursor,null,target.revision);
    }while(cursor);
    if(target.count!==null&&rows.size!==target.count)throw changed();
    return {...target,rows,files};
  }
  async function delta(base){
    let cursor='',target=null,files=base.files;
    const updates=new Map();
    do{
      let page;
      try{
        page=await api(pagePath('changes',{since:base.revision,history_since:base.history,generation:base.generation,
          cursor,revision:target?.revision??null,history_revision:target?.history??null}));
      }catch(error){
        if(error.status===404||error.status===405||error.status===501||error.code==='delta_unavailable')return null;
        throw error;
      }
      if(page.reset===true)return null;
      const version=stamp(page);
      if(!version.delta||version.generation!==base.generation||version.baseline!==base.baseline||
        version.revision<base.revision||version.history<base.history)return null;
      if(target&&!sameStamp(target,version))throw changed();
      target=version;
      if(!cursor&&target.history!==base.history){
        if(!validFiles(page.files))return null;
        files=page.files;
      }
      collectRows(updates,page.rows);
      cursor=nextCursor(page.next_cursor,cursor,base.revision,target.revision);
    }while(cursor);
    if((target.revision>base.revision)!==Boolean(updates.size))return null;
    const rows=updates.size?new Map(base.rows):base.rows;
    for(const entry of updates)rows.set(...entry);
    if(rows.size!==target.count)return null;
    return {...target,rows,files};
  }
  async function synchronize(base){
    for(let attempt=0;attempt<3;attempt++){
      try{
        if(base?.delta){
          const updated=await delta(base);
          if(updated)return updated;
          base=null;
        }
        return await full();
      }catch(error){if(error.status!==409||attempt===2)throw error}
    }
  }
  function view(saved){
    const state={version:1,rows:[...saved.rows],files:saved.files};
    if(saved.baseline!==null)state.baseline_index=saved.baseline;
    return state;
  }
  function load(){
    if(inFlight)return inFlight;
    inFlight=synchronize(snapshot).then(saved=>{
      snapshot=saved;
      return view(saved);
    }).finally(()=>{inFlight=null});
    return inFlight;
  }
  function chunksOf(rows){
    const chunks=[];let chunk=[],bytes=0;const encoder=new TextEncoder();
    for(const row of rows){const size=encoder.encode(JSON.stringify(row)).length;if(size>1500000)throw new Error('리뷰 한 건의 내용이 너무 깁니다. 파일을 확인해 주세요.');if(chunk.length&&(chunk.length>=500||bytes+size>1500000)){chunks.push(chunk);chunk=[];bytes=0}chunk.push(row);bytes+=size+1}
    if(chunk.length)chunks.push(chunk);return chunks;
  }
  window.BIBI_SHARED={
    canClear:false,
    uploadReceipt,
    async load(){return load()},
    async loadForUpload(){
      if(inFlight)await inFlight;
      if(!snapshot)return load();
      const remote=stamp(await api('status'));
      return matchesSnapshot(remote)?view(snapshot):load();
    },
    async upload(parsed){
      const rows=[...parsed.rows].map(([key,{baseline_member,...review}])=>[key,review]);
      const chunks=chunksOf(rows),id=crypto.randomUUID(),meta=parsed.summary;
      await api('start',{id,meta,chunks:chunks.length});
      for(let index=0;index<chunks.length;index++){
        const status=document.querySelector('#upSaveState');if(status)status.textContent=`공유 저장소에 전송 중… ${index+1}/${chunks.length}`;
        await api('chunk',{id,index,rows:chunks[index]});
      }
      const summary=await api('finish',{id});
      if(inFlight)await inFlight.catch(()=>{});
      return{summary,state:await load()};
    },
    async clear(){await api('clear',{});if(inFlight)await inFlight.catch(()=>{});snapshot=null},
    async refreshIfChanged(){
      if(syncing||document.hidden||!window.UPL||UPL.busy)return;
      syncing=true;
      try{const remote=stamp(await api('status'));if(!UPL.busy&&!matchesSnapshot(remote))await UPL.refresh()}
      catch(error){if(window.UPL){UPL.storageError=error.message;const el=document.querySelector('#upSaveState');if(el){el.textContent=error.message;el.style.color='var(--bad)'}}}
      finally{syncing=false}
    }
  };
  setInterval(()=>BIBI_SHARED.refreshIfChanged(),30000);
  window.addEventListener('focus',()=>BIBI_SHARED.refreshIfChanged());
})();
