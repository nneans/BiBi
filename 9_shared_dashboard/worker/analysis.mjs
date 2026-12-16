const SOURCE_COMMIT='ea4bcfa6a872213e9fefb3a16fd2d19244a22f02';
const CHECKPOINT='484fc725cf460e91da44f1f27da23de699293da05a21f64d822d49e6c4830d96';
const modelPath=p=>/^\/((mdl|asp)\.json|(m|mk|fl)\/s[0-9]{2,4}\.json)$/.test(p);
const runId=v=>typeof v==='string'&&/^[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}$/i.test(v);
const number=(v,a,b)=>Number.isSafeInteger(v)&&v>=a&&v<=b;
const hash=v=>typeof v==='string'&&/^[a-f0-9]{64}$/.test(v);
const CLAUDE_PAUSE_PREFIX='claude-wait-revision:';
function analysisStatus(state){
  if(state?.state!=='failed'||typeof state.error!=='string'||!state.error.startsWith(CLAUDE_PAUSE_PREFIX))return state;
  const revision=Number(state.error.slice(CLAUDE_PAUSE_PREFIX.length));
  if(!number(revision,0,Number.MAX_SAFE_INTEGER))return state;
  const next=state.revision<=state.processed_revision?'complete':revision===state.revision?'waiting_claude':'waiting';
  return {...state,state:next,error:null};
}
async function stagedJSON(env,args,helpers){
  const asset=await helpers.rpc(env,'bibi_ai_staged_get',args);
  try{
    const bytes=Uint8Array.from(atob(asset.body),c=>c.charCodeAt(0)),reader=new Blob([bytes]).stream().pipeThrough(new DecompressionStream('gzip')).getReader();
    const chunks=[];let size=0;while(true){const {value,done}=await reader.read();if(done)break;size+=value.length;if(size>16*1024*1024){await reader.cancel();throw Error('too large')}chunks.push(value);}
    const all=new Uint8Array(size);let offset=0;for(const c of chunks){all.set(c,offset);offset+=c.length;}
    const value=JSON.parse(new TextDecoder('utf-8',{fatal:true}).decode(all));
    if(!value||typeof value!=='object'||Array.isArray(value))throw Error('not object');
    return value;
  }catch{helpers.failure(400,'분석 결과 파일의 압축·JSON 형식을 확인해 주세요.');}
}
export async function workerAuthorization(request,env){
  if(!env.BIBI_WORKER_TOKEN||env.BIBI_WORKER_TOKEN.length<32)return Response.json({error:'분석용 PC가 아직 연결되지 않았습니다.'},{status:503});
  const provided=request.headers.get('authorization')||'',expected='Bearer '+env.BIBI_WORKER_TOKEN;
  const bytes=new TextEncoder(),a=new Uint8Array(await crypto.subtle.digest('SHA-256',bytes.encode(provided))),b=new Uint8Array(await crypto.subtle.digest('SHA-256',bytes.encode(expected)));
  let diff=0;for(let i=0;i<a.length;i++)diff|=a[i]^b[i];
  return diff?Response.json({error:'분석 PC 인증이 필요합니다.'},{status:401,headers:{'cache-control':'no-store'}}):null;
}
export async function analysisRoute(request,env,url,helpers){
  const {rpc,bodyJSON,failure,json}=helpers;
  if(!env.SUPABASE_URL||!env.SUPABASE_PUBLISHABLE_KEY||!env.BIBI_API_TOKEN)failure(503,'공유 분석 저장소가 준비되지 않았습니다.');
  if(url.pathname==='/api/analysis/status'&&request.method==='GET')return json(analysisStatus(await rpc(env,'bibi_ai_status',{})));
  if(!url.pathname.startsWith('/api/analysis/worker/')||request.method!=='POST')return json({error:'지원하지 않는 분석 요청입니다.'},404);
  const route=url.pathname.slice('/api/analysis/worker/'.length),body=await bodyJSON(request);
  if(route==='claim'){
    if(typeof body.worker!=='string'||body.worker.length<1||body.worker.length>80)failure(400,'분석 PC 이름을 확인해 주세요.');
    return json(await rpc(env,'bibi_ai_claim',{p_worker:body.worker}));
  }
  if(!runId(body.run_id))failure(400,'분석 작업 ID를 확인해 주세요.');
  const args={p_run_id:body.run_id};
  if(route==='heartbeat'){
    if(!['prepare','download','analyse','maps','keywords','export','publish'].includes(body.phase)||!number(body.done,0,1000000)||!number(body.total,body.done,1000000)||typeof(body.detail??'')!=='string'||(body.detail||'').length>200)failure(400,'분석 진행 정보를 확인해 주세요.');
    return json(await rpc(env,'bibi_ai_heartbeat',{...args,p_phase:body.phase,p_done:body.done,p_total:body.total,p_detail:body.detail||''}));
  }
  if(route==='rows'){
    if(body.cursor!==undefined&&(typeof body.cursor!=='string'||(body.cursor!==''&&!hash(body.cursor))))failure(400,'분석 페이지 정보를 확인해 주세요.');
    return json(await rpc(env,'bibi_ai_rows',{...args,p_cursor:body.cursor||''}));
  }
  if(route==='asset'){
    if(typeof body.path!=='string'||!modelPath(body.path)||!number(body.total,1,128)||!number(body.index,0,body.total-1)||!hash(body.sha256)||typeof body.body!=='string'||body.body.length<1||body.body.length>250000||body.body.length%4||!/^[A-Za-z0-9+/]*={0,2}$/.test(body.body))failure(400,'분석 결과 파일을 확인해 주세요.');
    const result=await rpc(env,'bibi_ai_asset_put',{...args,p_path:body.path,p_index:body.index,p_total:body.total,p_sha256:body.sha256,p_body:body.body});
    if(body.index===body.total-1){
      const assetArgs={...args,p_path:body.path,p_total:body.total,p_sha256:body.sha256};
      await stagedJSON(env,assetArgs,helpers);
      await rpc(env,'bibi_ai_validate_asset',assetArgs);
    }
    return json(result);
  }
  if(route==='publish'){
    const m=body.meta,list=body.manifest;
    if(!m||m.checkpoint_id!==CHECKPOINT||m.source_commit!==SOURCE_COMMIT||typeof m.until!=='string'||!/^\d{4}-\d{2}-\d{2}$/.test(m.until)||!number(m.products,1,1000000)||!number(m.review_count,0,100000000)||
      !Array.isArray(list)||list.length<2||list.length>1024||!list.every(a=>a&&modelPath(a.path)&&number(a.total,1,128)&&hash(a.sha256))||new Set(list.map(a=>a.path)).size!==list.length||!list.some(a=>a.path==='/mdl.json')||!list.some(a=>a.path==='/asp.json'))failure(400,'최종 모델의 완성된 결과와 출처가 필요합니다.');
    const correctionHash=m.review_corrections_sha256;
    if(correctionHash!==undefined&&!hash(correctionHash))failure(400,'검수 판정 버전을 확인해 주세요.');
    const prior=await rpc(env,'bibi_ai_run_status',args);
    if(prior.complete)return json({published:true,idempotent:true,live_run:prior.live_run});
    const read=async path=>{const a=list.find(a=>a.path===path);return stagedJSON(env,{...args,p_path:path,p_total:a.total,p_sha256:a.sha256},helpers)};
    const mdl=await read('/mdl.json'),asp=await read('/asp.json');
    if(!mdl.p||!asp.p||!asp.shard||!Array.isArray(asp.order)||!Array.isArray(asp.aspects)||asp.aspects.length!==13||mdl.until!==m.until||Object.keys(mdl.p).length!==m.products||asp.order.length!==m.products||new Set(asp.order).size!==asp.order.length||
      !asp.order.every(pid=>mdl.p[pid]&&asp.p[pid]&&number(asp.shard[pid],0,9999)))failure(400,'모델·속성·상품 목록이 일치하지 않습니다.');
    const required=new Set(['/mdl.json','/asp.json']);
    for(const shard of new Set(asp.order.map(pid=>asp.shard[pid])))for(const dir of ['m','mk','fl'])required.add('/'+dir+'/s'+String(shard).padStart(2,'0')+'.json');
    if([...required].some(p=>!list.some(a=>a.path===p)))failure(400,'지도·키워드·분석 과정 결과가 모두 필요합니다.');
    return json(await rpc(env,'bibi_ai_publish',{...args,p_manifest:list,p_meta:{until:m.until,checkpoint_id:m.checkpoint_id,source_commit:m.source_commit,products:m.products,review_count:m.review_count,
      ...(correctionHash===undefined?{}:{review_corrections_sha256:correctionHash})}}));
  }
  if(route==='pause'){
    if(Object.keys(body).some(key=>key!=='run_id'&&key!=='revision')||
      (body.revision!==undefined&&!number(body.revision,0,Number.MAX_SAFE_INTEGER)))failure(400,'분석 작업 ID와 버전을 확인해 주세요.');
    try{return json(await rpc(env,'bibi_ai_pause_claude',args));}
    catch(error){
      if(error.code!=='pause_unavailable'||body.revision===undefined)throw error;
      return json(await rpc(env,'bibi_ai_fail',{...args,p_error:CLAUDE_PAUSE_PREFIX+body.revision}));
    }
  }
  if(route==='fail')return json(await rpc(env,'bibi_ai_fail',{...args,p_error:'분석이 중단되었습니다. 분석 PC의 실행 기록을 확인해 주세요.'}));
  return json({error:'지원하지 않는 분석 요청입니다.'},404);
}
export async function analysisAsset(request,env,url,helpers){
  if(!modelPath(url.pathname)||url.searchParams.get('ai_run')==='baseline')return null;
  const snapshot=url.searchParams.get('ai_run');
  if(snapshot&&!runId(snapshot))helpers.failure(400,'분석 결과 버전을 확인해 주세요.');
  const asset=await helpers.rpc(env,'bibi_ai_asset_get',{p_path:url.pathname,p_run_id:snapshot||null});
  if(!asset)return null;
  if(asset.missing)return helpers.json({error:'이 분석 결과에는 해당 자료가 없습니다.'},404);
  const bytes=Uint8Array.from(atob(asset.body),c=>c.charCodeAt(0));
  return new Response(request.method==='HEAD'?null:new Blob([bytes]).stream().pipeThrough(new DecompressionStream('gzip')),
    {headers:{'content-type':'application/json; charset=utf-8','cache-control':'private, no-store','x-content-type-options':'nosniff','x-bibi-ai-run':asset.run_id}});
}
