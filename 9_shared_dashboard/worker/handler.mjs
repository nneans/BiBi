import { ASSETS } from './assets.mjs';
import { passwordGate } from './password.mjs';
import { workerAuthorization, analysisRoute, analysisAsset } from './analysis.mjs';
import { reviewCorrectionsRoute, reviewCorrectionsWorkerRoute } from './review-corrections.mjs';
import { baselineMembershipVersion, withBaselineMembership } from './baseline-membership.mjs';
const MAX_BODY=2*1024*1024;
const uuid=value=>typeof value==='string'&&/^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(value);
const integer=(value,min,max)=>Number.isSafeInteger(value)&&value>=min&&value<=max;
function json(body,status=200){return Response.json(body,{status,headers:{'cache-control':'private, no-store','x-content-type-options':'nosniff'}});}
function failure(status,message,code){const e=new Error(message);e.status=status;e.code=code;throw e;}
async function bodyJSON(request){
  if(!request.headers.get('content-type')?.startsWith('application/json'))failure(415,'JSON 형식으로 요청해 주세요.');
  const reader=request.body?.getReader();if(!reader)failure(400,'요청 내용이 없습니다.');
  const chunks=[];let size=0;
  while(true){const {done,value}=await reader.read();if(done)break;size+=value.byteLength;if(size>MAX_BODY){await reader.cancel();failure(413,'한 번에 전송하는 데이터가 너무 큽니다.');}chunks.push(value);}
  const buffer=new Uint8Array(size);let offset=0;for(const chunk of chunks){buffer.set(chunk,offset);offset+=chunk.length;}
  try{const body=JSON.parse(new TextDecoder().decode(buffer));if(!body||Array.isArray(body)||typeof body!=='object')throw Error();return body;}catch{failure(400,'요청 형식을 확인해 주세요.');}
}
async function rpc(env,name,args){
  const response=await fetch(env.SUPABASE_URL+'/rest/v1/rpc/'+name,{method:'POST',headers:{apikey:env.SUPABASE_PUBLISHABLE_KEY,'content-type':'application/json'},body:JSON.stringify({p_token:env.BIBI_API_TOKEN,...args}),signal:AbortSignal.timeout(45000)});
  const result=await response.json().catch(()=>null);
  if(!response.ok){
    if(name==='bibi_changes'&&result?.code==='PGRST202')failure(404,'이 서버에서는 증분 동기화를 사용할 수 없습니다.','delta_unavailable');
    if(name==='bibi_ai_pause_claude'&&result?.code==='PGRST202')failure(404,'이 서버에서는 분석 대기 함수를 사용할 수 없습니다.','pause_unavailable');
    if(/^bibi_(review_(submit|decide|list)|ai_corrections)$/.test(name)&&result?.code==='PGRST202')failure(503,'검수함 저장소가 아직 연결되지 않았습니다.','review_corrections_unavailable');
    if(name==='bibi_ai_training_examples'&&result?.code==='PGRST202')failure(503,'학습 자료 내려받기가 아직 준비되지 않았습니다.','review_training_unavailable');
    if(name.startsWith('bibi_keyword_')||name.startsWith('bibi_star_keyword_')){
      if(result?.code==='40001')failure(409,'리뷰가 갱신되었습니다. 키워드 목록을 다시 불러와 주세요.','40001');
      if(result?.code==='PGRST202'||result?.code==='PT503')failure(503,'키워드 색인을 준비하고 있습니다. 잠시 후 다시 열어 주세요.');
      if(result?.code==='22023')failure(400,'키워드 조회 조건을 확인해 주세요.');
    }
    if(result?.code==='40001')failure(409,'공유 데이터가 변경되었거나 업로드가 만료되었습니다. 새로고침한 뒤 다시 시도해 주세요.','40001');
    if(result?.code==='42501')failure(403,'공유 데이터 접근 권한을 확인해 주세요.');
    if(response.status<500&&result?.code==='P0001')failure(400,'업로드 데이터 형식이나 전송 상태를 확인해 주세요.');
    failure(502,'공유 저장소에 연결하지 못했습니다. 잠시 후 다시 시도해 주세요.');
  }
  return result;
}
function validateRows(rows){
  return Array.isArray(rows)&&rows.length<=500&&rows.every(entry=>{
    if(!Array.isArray(entry)||entry.length!==2||typeof entry[0]!=='string'||entry[0].length>200000)return false;
    const r=entry[1];return r&&typeof r.pid==='string'&&/^[A-Za-z0-9][A-Za-z0-9_-]{0,99}$/.test(r.pid)&&typeof r.name==='string'&&r.name.length<=2000&&typeof r.txt==='string'&&r.txt.length<=200000&&
      ['review_id','related_review_id'].every(k=>r[k]===undefined||(typeof r[k]==='string'&&r[k].length<=300))&&(r.raw_txt===undefined||(typeof r.raw_txt==='string'&&r.raw_txt.length<=200000))&&
      integer(r.r,1,5)&&integer(r.t,Date.UTC(2000,0,1),Date.UTC(2100,0,1))&&[r.m1,r.photo,r.rel].every(n=>n===0||n===1);
  });
}
function queryValue(params,name,alias){
  const preferred=params.get(name),legacy=alias?params.get(alias):null;
  if(preferred!==null&&legacy!==null&&preferred!==legacy)failure(400,'페이지 정보가 올바르지 않습니다.');
  return preferred??legacy;
}
function queryVersion(params,name,{required=false,alias}={}){
  const value=queryValue(params,name,alias);
  if(value===null&&!required)return null;
  if(value===null||!/^\d+$/.test(value)||!integer(Number(value),0,Number.MAX_SAFE_INTEGER))failure(400,'버전 정보가 올바르지 않습니다.');
  return Number(value);
}
async function companyAsset(request, env, assetPath, manifest){
  const type=Object.hasOwn(manifest.files,assetPath)?manifest.files[assetPath]:null;
  if(!type)return json({error:'대시보드 파일을 찾을 수 없습니다.'},404);
  if(!validDatabase(env))return json({error:'공유 저장소 연결 설정이 준비되지 않았습니다.'},503);
  try{
    const asset=await fetch(env.SUPABASE_URL+'/rest/v1/rpc/bibi_company_asset',{
      method:'POST', redirect:'manual', headers:{apikey:env.SUPABASE_PUBLISHABLE_KEY,'content-type':'application/json',
        accept:'application/octet-stream','accept-encoding':'identity'},
      body:JSON.stringify({p_token:env.BIBI_API_TOKEN,p_release:manifest.package_sha,p_path:assetPath}),
      signal:AbortSignal.timeout(45000),
    });
    if(asset.status!==200||!asset.body||asset.headers.get('content-length')==='0'||
        asset.headers.get('content-type')?.split(';',1)[0].trim().toLowerCase()!=='application/octet-stream'){
      await asset.body?.cancel();
      return json({error:'대시보드 파일을 불러오지 못했습니다.'},503);
    }
    const headers=new Headers({
      'content-type':type,
      'cache-control':'private, no-store', 'cdn-cache-control':'no-store',
      'cloudflare-cdn-cache-control':'no-store', 'x-content-type-options':'nosniff',
    });
    if(request.method==='HEAD'){
      await asset.body.cancel();
      return new Response(null,{headers});
    }
    return new Response(asset.body.pipeThrough(new DecompressionStream('gzip')),{headers});
  }catch{return json({error:'대시보드 파일을 불러오지 못했습니다.'},503);}
}
function validDatabase(env){
  return /^https:\/\/[a-z0-9-]+\.supabase\.co$/.test(env.SUPABASE_URL||'')&&env.SUPABASE_PUBLISHABLE_KEY&&env.BIBI_API_TOKEN;
}
async function keywords(request,env,url){
  const match=/^\/api\/keywords\/(ratings\/)?(rank|reviews)$/.exec(url.pathname);
  if(!match)return json({error:'지원하지 않는 키워드 요청입니다.'},404);
  const ratings=Boolean(match[1]),route=match[2];
  if(request.method!=='GET')return json({error:'조회 요청만 지원합니다.'},405);
  if(!validDatabase(env))failure(503,'공유 저장소 연결 설정이 준비되지 않았습니다.');
  const params=url.searchParams,from=params.get('from'),to=params.get('to');
  const month=/^\d{4}-(0[1-9]|1[012])$/;
  const source=params.get('source')??'all',product=params.get('product'),category=params.get('category');
  if(!month.test(from??'')||!month.test(to??'')||from>to||!['all','upload'].includes(source)||
     (product!==null&&!/^[A-Za-z0-9][A-Za-z0-9_-]{0,99}$/.test(product))||
     (category!==null&&(!category.trim()||category.length>100)))failure(400,'키워드 조회 조건을 확인해 주세요.');
  const scope={p_from:from,p_to:to,p_category:category,p_product:product,p_source:source};
  const revision=params.get('revision');
  if(revision!==null&&(!revision.length||revision.length>150))failure(400,'키워드 버전을 확인해 주세요.');
  scope.p_revision=revision;
  if(ratings){
    const stars=params.getAll('rating');
    if(params.has('side')||stars.length>1||(stars.length===1&&!/^[1-5]$/.test(stars[0])))failure(400,'별점은 1점부터 5점까지 선택할 수 있습니다.');
    scope.p_rating=stars.length?Number(stars[0]):null;
  }
  const prefix=ratings?'bibi_star_keyword_':'bibi_keyword_';
  if(route==='rank')return json(await rpc(env,prefix+'rank',scope));
  const side=params.get('side'),group=params.get('group'),cursor=params.get('cursor');
  const limit=queryVersion(params,'limit')??25;
  if((!ratings&&!['p','n'].includes(side))||!group||group.length>100||limit<1||limit>50||
     (cursor!==null&&(!cursor.length||cursor.length>512)))failure(400,'키워드 원문 조회 조건을 확인해 주세요.');
  if(!ratings)scope.p_side=side;
  return json(await rpc(env,prefix+'reviews',{...scope,p_group:group,p_cursor:cursor,p_limit:limit}));
}
async function api(request,env,url,actor){
  if(request.method==='POST'&&request.headers.get('origin')!==url.origin)failure(403,'이 대시보드에서 직접 요청해 주세요.');
  if(!validDatabase(env))failure(503,'공유 저장소 연결 설정이 준비되지 않았습니다.');
  const route=url.pathname.slice('/api/shared/'.length);
  if(route==='clear')failure(403,'공개 대시보드에서는 전체 삭제를 사용할 수 없습니다.');
  if(request.method==='GET'){
    if(route==='status'){
      const status=await rpc(env,'bibi_status',{}),baseline_index=await baselineMembershipVersion();
      return json(baseline_index===null?status:{...status,baseline_index});
    }
    if(route==='page'){
      const cursor=queryValue(url.searchParams,'cursor','p_cursor')||'';
      const revision=queryVersion(url.searchParams,'revision',{alias:'p_revision'});
      if(cursor&&!/^[a-f0-9]{64}$/.test(cursor))failure(400,'페이지 정보가 올바르지 않습니다.');
      return json(await withBaselineMembership(await rpc(env,'bibi_page',{p_cursor:cursor,p_revision:revision,p_limit:500})));
    }
    if(route==='changes'){
      const params=url.searchParams,cursor=queryValue(params,'cursor','p_cursor')||'';
      const since=queryVersion(params,'since',{required:true}),historySince=queryVersion(params,'history_since',{required:true});
      const generation=queryVersion(params,'generation',{required:true}),revision=queryVersion(params,'revision',{alias:'p_revision'});
      const history=queryVersion(params,'history_revision');
      if((revision===null)!==(history===null)||(cursor&&(revision===null||!/^\d{1,16}:[a-f0-9]{64}$/.test(cursor)||
        !integer(Number(cursor.split(':',1)[0]),since+1,revision))))failure(400,'페이지 정보가 올바르지 않습니다.');
      const changes=await rpc(env,'bibi_changes',{p_since:since,p_history_since:historySince,p_generation:generation,
        p_cursor:cursor,p_revision:revision,p_history_revision:history,p_limit:500});
      return json(await withBaselineMembership(changes));
    }
  }else if(request.method==='POST'){
    const body=await bodyJSON(request);
    if(!uuid(body.id))failure(400,'업로드 ID가 올바르지 않습니다.');
    if(route==='start'){
      const m=body.meta;if(!m||typeof m.name!=='string'||m.name.length<1||m.name.length>300||!['rows','added','dup','bad','hidden'].every(k=>integer(m[k],0,1000000))||!integer(body.chunks,0,20000))failure(400,'업로드 정보를 확인해 주세요.');
      return json(await rpc(env,'bibi_start',{p_id:body.id,p_actor:actor,p_meta:{name:m.name,rows:m.rows,added:m.added,dup:m.dup,bad:m.bad,hidden:m.hidden},p_chunks:body.chunks}));
    }
    if(route==='chunk'){
      if(!integer(body.index,0,19999)||!validateRows(body.rows))failure(400,'리뷰 데이터 형식을 확인해 주세요.');
      const rows=body.rows.map(([key,{baseline_member,...review}])=>[key,review]);
      return json(await rpc(env,'bibi_chunk',{p_id:body.id,p_actor:actor,p_index:body.index,p_rows:rows}));
    }
    if(route==='finish')return json(await rpc(env,'bibi_finish',{p_id:body.id,p_actor:actor}));
  }
  return json({error:'지원하지 않는 요청입니다.'},404);
}
export function createDashboardWorker(companyAssets=null){return {
  async fetch(request,env,ctx){
    const incoming=new URL(request.url),workerRoute=incoming.pathname.startsWith('/api/analysis/worker/');
    const denied=await (workerRoute?workerAuthorization(request,env):passwordGate(request,env));if(denied)return denied;
    const helpers={rpc,bodyJSON,failure,json};
    if(incoming.pathname.startsWith('/api/keywords/')){
      try{return await keywords(request,env,incoming);}
      catch(error){return json({error:error.status?error.message:'키워드를 불러오지 못했습니다.',...(error.code?{code:error.code}:{})},error.status||502);}
    }
    if(incoming.pathname.startsWith('/api/analysis/')){
      const correctionsRoute=['/api/analysis/worker/corrections','/api/analysis/worker/training-examples'].includes(incoming.pathname);
      try{return await (correctionsRoute?reviewCorrectionsWorkerRoute(request,env,incoming,helpers):analysisRoute(request,env,incoming,helpers))}catch(error){return json({error:error.status?error.message:'분석 요청을 처리하지 못했습니다.',...(error.code?{code:error.code}:{})},error.status||502)}
    }
    const url=new URL(request.url),cookie=request.headers.get('cookie')||'';
    let visitor=cookie.split(';').map(s=>s.trim()).find(s=>s.startsWith('bibi_visitor='))?.slice('bibi_visitor='.length);
    const isNewVisitor=!uuid(visitor);if(isNewVisitor)visitor=crypto.randomUUID();
    // This anonymous ID only keeps one upload's chunks together. No account or
    // ChatGPT identity is required, and it grants no destructive operation.
    const actor='visitor:'+visitor;
    const withVisitor=response=>{if(isNewVisitor)response.headers.append('set-cookie','bibi_visitor='+visitor+'; Path=/; HttpOnly; SameSite=Lax; Max-Age=31536000'+(url.protocol==='https:'?'; Secure':''));return response};
    if(url.pathname.startsWith('/api/review-corrections/')){
      try{return withVisitor(await reviewCorrectionsRoute(request,env,url,helpers,actor));}catch(error){return withVisitor(json({error:error.status?error.message:'검수 요청을 처리하지 못했습니다.',...(error.code?{code:error.code}:{})},error.status||502));}
    }
    if(url.pathname.startsWith('/api/shared/')){
      try{return withVisitor(await api(request,env,url,actor));}catch(error){return withVisitor(json({error:error.status?error.message:'공유 저장소 요청을 처리하지 못했습니다. 잠시 후 다시 시도해 주세요.',...(error.code?{code:error.code}:{})},error.status||502));}
    }
    if(request.method!=='GET'&&request.method!=='HEAD')return new Response('Method not allowed',{status:405});
    try{const model=await analysisAsset(request,env,url,helpers);if(model)return withVisitor(model)}catch(error){return json({error:error.status?error.message:'분석 결과를 불러오지 못했습니다.',...(error.code?{code:error.code}:{})},error.status||502)}
    const assetPath=url.pathname==='/'?'/index.html':url.pathname;
    if(companyAssets)return withVisitor(await companyAsset(request,env,assetPath,companyAssets));
    const asset=ASSETS[assetPath];if(!asset)return new Response('Not found',{status:404});
    const bytes=Uint8Array.from(atob(asset.body),char=>char.charCodeAt(0));
    // The Sites dispatch layer owns transport compression. Decode the embedded
    // bytes here so a stripped Content-Encoding header cannot corrupt the page.
    const body=request.method==='HEAD'?null:new Blob([bytes]).stream().pipeThrough(new DecompressionStream('gzip'));
    return withVisitor(new Response(body,{headers:{'content-type':asset.type,'cache-control':'private, no-store','x-content-type-options':'nosniff'}}));
  }
};}
export default createDashboardWorker();
