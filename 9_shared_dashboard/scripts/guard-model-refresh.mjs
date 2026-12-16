import fs from 'node:fs';
import path from 'node:path';
const root=path.resolve(import.meta.dirname,'..'),template=path.join(root,'source/소스코드/template.html');
let t=fs.readFileSync(template,'utf8');
t=t.replace('<script id="appcode" type="text/plain">','<script id="appcode" type="text/plain">\nconst APP_INSTANCE=window.__bibiAppInstance;');
const old="const xload=p=>XF[p]||(XF[p]=fetch(window.BIBI_ANALYSIS?BIBI_ANALYSIS.assetUrl(p):p).then(r=>{if(!r.ok){if(r.status===409)window.BIBI_ANALYSIS?.refresh();throw new Error(r.status)}return r.json()}).catch(e=>{delete XF[p];throw e}));";
const next="const xload=p=>XF[p]||(XF[p]=fetch(window.BIBI_ANALYSIS?BIBI_ANALYSIS.assetUrl(p):p).then(async r=>{if(!r.ok){if(r.status===409)window.BIBI_ANALYSIS?.refresh();throw new Error(r.status)}const data=await r.json();return APP_INSTANCE===window.__bibiAppInstance?data:new Promise(()=>{})}).catch(e=>{delete XF[p];if(APP_INSTANCE!==window.__bibiAppInstance)return new Promise(()=>{});throw e}));";
if(!t.includes(old))throw Error('Missing model refresh anchor');t=t.replace(old,next);
t=t.replace("최근 $"+"{D.recent.join(' ~ ')} · 상단 날짜","최근 $"+"{(m.rm||D.recent).join(' ~ ')} · 상단 날짜");
fs.writeFileSync(template,t);
for(const file of [template,path.join(root,'source/소스코드/boot18.js')]){
  const s=fs.readFileSync(file,'utf8').replace("ac=new AbortController();window.__appStop=null;","window.__bibiAppInstance=(window.__bibiAppInstance||0)+1;ac=new AbortController();window.__appStop=null;");
  fs.writeFileSync(file,s);
}
new Function('DATA',fs.readFileSync(template,'utf8').match(/<script id="appcode" type="text\/plain">([\s\S]*?)<\/script>/)[1]);
console.log('Guarded late model responses across snapshot refresh.');
