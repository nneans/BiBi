import test from 'node:test';
import assert from 'node:assert/strict';
import {pbkdf2Sync} from 'node:crypto';
import worker from '../dist/server/index.js';
import {issueSession} from '../worker/password.mjs';
const origin='https://dashboard.example';
const salt='1234567890abcdef1234567890abcdef';
const env={BIBI_PASSWORD_VERIFIER:salt+':'+pbkdf2Sync('test-password',salt,100000,32,'sha256').toString('hex'),BIBI_SESSION_SECRET:'test-session-secret-'.repeat(3)};
const req=(path,opts={})=>new Request(origin+path,opts);
async function login(password='test-password',headers={}){return worker.fetch(req('/auth/login',{method:'POST',headers:{Origin:origin,'Content-Type':'application/x-www-form-urlencoded',...headers},body:new URLSearchParams({password})}),env,{});}
test('all data and APIs are protected before password entry',async()=>{
  for(const path of ['/','/index.html','/mdl.json','/asp.json','/m/s00.json','/shared-client.js','/api/shared/status']){
    const r=await worker.fetch(req(path),env,{});
    assert.equal(r.status,path.startsWith('/api/')?401:path==='/'||path==='/index.html'?200:401);
    const s=await r.text();assert.ok(!s.includes('642172'));assert.ok(!s.includes('window.BASE='));
  }
});
test('bad password and cross-origin login fail',async()=>{
  assert.equal((await login('wrong')).status,401);
  assert.equal((await login('test-password',{Origin:'https://evil.example'})).status,403);
});
test('password grants signed HttpOnly access, and tampering fails',async()=>{
  const r=await login();assert.equal(r.status,303);const cookie=r.headers.get('set-cookie');
  assert.match(cookie,/HttpOnly/);assert.match(cookie,/Secure/);assert.match(cookie,/SameSite=Strict/);
  const session=cookie.split(';')[0];
  const page=await worker.fetch(req('/',{headers:{Cookie:session}}),env,{});assert.equal(page.status,200);assert.ok(!(await page.text()).includes('공용 비밀번호'));
  const denied=await worker.fetch(req('/mdl.json',{headers:{Cookie:session+'x'}}),env,{});assert.equal(denied.status,401);
});
test('missing auth configuration fails closed and logout clears cookie',async()=>{
  assert.equal((await worker.fetch(req('/mdl.json'),{},{})).status,503);
  const r=await worker.fetch(req('/auth/logout',{method:'POST',headers:{Origin:origin}}),env,{});assert.equal(r.status,303);assert.match(r.headers.get('set-cookie'),/Max-Age=0/);
});
test('expired sessions and forged platform identities cannot read raw reviews',async()=>{
  const expired=await issueSession(env,Math.floor(Date.now()/1000)-50000);
  for(const cookie of ['bibi_session='+expired,'bibi_session=1234567890.forged.invalid']){
    const r=await worker.fetch(req('/m/s00.json',{headers:{Cookie:cookie,'oai-authenticated-user-id':'owner'}}),env,{});assert.equal(r.status,401);
  }
});
test('repeated incorrect passwords are throttled',async()=>{
  for(let i=0;i<20;i++)assert.equal((await login('wrong',{'cf-connecting-ip':'192.0.2.123'})).status,401);
  assert.equal((await login('test-password',{'cf-connecting-ip':'192.0.2.123'})).status,429);
});
