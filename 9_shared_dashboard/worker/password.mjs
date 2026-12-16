const encoder=new TextEncoder(),TTL=12*60*60,attempts=new Map();
const hex=bytes=>Array.from(new Uint8Array(bytes),x=>x.toString(16).padStart(2,'0')).join('');
async function signature(value,secret){const key=await crypto.subtle.importKey('raw',encoder.encode(secret),{name:'HMAC',hash:'SHA-256'},false,['sign']);return hex(await crypto.subtle.sign('HMAC',key,encoder.encode(value)));}
function equal(a,b){if(a.length!==b.length)return false;let d=0;for(let i=0;i<a.length;i++)d|=a.charCodeAt(i)^b.charCodeAt(i);return d===0;}
function response(body,status=200,headers={}){return new Response(body,{status,headers:{'cache-control':'private, no-store','x-content-type-options':'nosniff','referrer-policy':'same-origin',...headers}});}
function loginPage(error='',status=200){return response(`<!doctype html><html lang="ko"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>비비수산 대시보드</title><style>body{margin:0;background:#f1f6fa;color:#123a6b;font:16px system-ui;display:grid;place-items:center;min-height:100dvh}main{box-sizing:border-box;width:min(90vw,400px);padding:32px;background:white;border-radius:18px;box-shadow:0 8px 40px #123a6b15}h1{font-size:23px}p{color:#596b7b;line-height:1.6}label{display:block;margin:22px 0 8px}input,button{box-sizing:border-box;width:100%;font:inherit;padding:13px;border-radius:8px}input{border:1px solid #b8c9d6}button{margin-top:14px;border:0;background:#176db6;color:white;cursor:pointer}.error{color:#a52424}</style><main><h1>비비수산 리뷰 대시보드</h1><p>공용 비밀번호를 입력해 주세요.</p><form action="/auth/login" method="post"><label for="password">비밀번호</label><input id="password" name="password" type="password" required autocomplete="current-password" maxlength="256" autofocus><button>대시보드 열기</button>${error?'<p class="error" role="alert">'+error+'</p>':''}</form></main></html>`,status,{'content-type':'text/html; charset=utf-8','content-security-policy':"default-src 'none'; style-src 'unsafe-inline'; form-action 'self'; base-uri 'none'; frame-ancestors 'none'"});}
function cookie(value,url,age=TTL){return 'bibi_session='+value+'; Path=/; HttpOnly; SameSite=Strict; Max-Age='+age+(url.protocol==='https:'?'; Secure':'');}
export async function issueSession(env,now=Math.floor(Date.now()/1000)){const value=String(now+TTL)+'.'+crypto.randomUUID();return value+'.'+await signature(value,env.BIBI_SESSION_SECRET+env.BIBI_PASSWORD_VERIFIER);}
export async function passwordGate(request,env){
  const url=new URL(request.url),auth=url.pathname.startsWith('/auth/');
  if(!/^[a-f0-9]{32}:[a-f0-9]{64}$/.test(env.BIBI_PASSWORD_VERIFIER||'')||(env.BIBI_SESSION_SECRET||'').length<32)return response('비밀번호 연결 설정을 준비 중입니다.',503);
  if(auth){
    if(request.method!=='POST')return response('Method not allowed',405);
    if(request.headers.get('origin')!==url.origin)return response('이 대시보드에서 직접 요청해 주세요.',403);
    if(url.pathname==='/auth/logout')return response(null,303,{location:'/', 'set-cookie':cookie('',url,0)});
    if(url.pathname!=='/auth/login')return response('Not found',404);
    if(!request.headers.get('content-type')?.startsWith('application/x-www-form-urlencoded'))return response('Invalid form',415);
    const ip=request.headers.get('cf-connecting-ip')||'unknown',now=Date.now();
    if(attempts.size>10000)for(const [k,v]of attempts)if(now-v.s>900000)attempts.delete(k);
    if(attempts.size>10000&&!attempts.has(ip))return loginPage('잠시 후 다시 시도해 주세요.',429);
    const a=attempts.get(ip);if(a&&now-a.s<900000&&a.n>=20)return loginPage('시도가 너무 많습니다. 15분 후 다시 입력해 주세요.',429);
    const entry=a&&now-a.s<900000?a:{s:now,n:0};entry.n++;attempts.set(ip,entry);
    const reader=request.body?.getReader();let body='',size=0;
    if(reader)while(true){const {done,value}=await reader.read();if(done)break;size+=value.length;if(size>4096){await reader.cancel();return response('Form too large',413)}body+=new TextDecoder().decode(value);}
    const password=new URLSearchParams(body).get('password')||'';
    if(password.length>256)return loginPage('비밀번호를 확인해 주세요.',401);
    const [salt,expected]=env.BIBI_PASSWORD_VERIFIER.split(':'),key=await crypto.subtle.importKey('raw',encoder.encode(password),'PBKDF2',false,['deriveBits']);
    const actual=hex(await crypto.subtle.deriveBits({name:'PBKDF2',hash:'SHA-256',salt:encoder.encode(salt),iterations:100000},key,256));
    if(!equal(actual,expected))return loginPage('비밀번호를 확인해 주세요.',401);
    return response(null,303,{location:'/', 'set-cookie':cookie(await issueSession(env),url)});
  }
  const value=(request.headers.get('cookie')||'').split(';').map(s=>s.trim()).find(s=>s.startsWith('bibi_session='))?.slice(13)||'';
  const match=/^(\d{10})\.([a-f0-9-]{36})\.([a-f0-9]{64})$/.exec(value),now=Math.floor(Date.now()/1000);
  if(match&&+match[1]>now&&+match[1]<=now+TTL){const expected=await signature(match[1]+'.'+match[2],env.BIBI_SESSION_SECRET+env.BIBI_PASSWORD_VERIFIER);if(equal(match[3],expected))return null;}
  if((url.pathname==='/'||url.pathname==='/index.html')&&(request.method==='GET'||request.method==='HEAD'))return loginPage();
  return response(JSON.stringify({error:'비밀번호를 입력한 뒤 다시 열어 주세요.'}),401,{'content-type':'application/json; charset=utf-8'});
}
