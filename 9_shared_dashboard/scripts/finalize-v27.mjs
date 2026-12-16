import fs from 'node:fs';
import path from 'node:path';
const root=path.resolve(import.meta.dirname,'..'),file=path.join(root,'source/소스코드/template.html');
let t=fs.readFileSync(file,'utf8');
t=t.replaceAll('r.MD.d?.p[p.id]','MD.d?.p[r.p.id]');
t=t.replaceAll("'モデル資料を読み込めませんでした。'.replace('モデル資料を読み込めませんでした。','모델 자료를 불러오지 못했습니다. 새로고침해 주세요.')","'모델 자료를 불러오지 못했습니다. 새로고침해 주세요.'");
t=t.replaceAll('new Uint16Array(ND)','new Float64Array(ND)').replaceAll('new Int32Array(ND+1)','new Float64Array(ND+1)').replace('상품별 누적합은 Int32Array','상품별 누적합은 Float64Array');
// Sparse aggregation can emit repeated days for baseline + uploads: sum them.
t=t.replace('p.d.forEach((d,i)=>a[d]=v[i]||0)','p.d.forEach((d,i)=>a[d]+=v[i]||0)');
fs.writeFileSync(file,t);
const data=path.join(root,'source/소스코드/data.json'),d=JSON.parse(fs.readFileSync(data,'utf8'));delete d.ai;fs.writeFileSync(data,JSON.stringify(d));
for(const f of [file,path.join(root,'source/소스코드/boot18.js')]){let s=fs.readFileSync(f,'utf8').replace('total:meta.n,ai:B.ai,meta','total:meta.n,meta');fs.writeFileSync(f,s);}
const code=t.match(/<script id="appcode" type="text\/plain">([\s\S]*?)<\/script>/)[1];new Function('DATA',code);
console.log('Application syntax checked, legacy payload removed, sparse daily counts preserved.');
