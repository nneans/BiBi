import fs from 'node:fs';
import path from 'node:path';
const root=path.resolve(import.meta.dirname,'..'),original='C:/Users/user/Desktop/비비수산_대시보드_v23/비비수산_대시보드_v23';
const read=p=>fs.readFileSync(p,'utf8').replace(/\r\n/g,'\n');
const rules=read(path.join(root,'source/소스코드/rules18.json'));
function once(text,before,after,label){if(!text.includes(before)||text.indexOf(before)!==text.lastIndexOf(before))throw Error('Expected one '+label);return text.replace(before,()=>after);}
for(const relative of ['소스코드/template.html','대시보드/index.html']){
  let text=read(path.join(original,relative));
  for(const file of ['boot18.js','up18.js','up18.html']){
    const compile=s=>relative.startsWith('대시보드')&&file==='boot18.js'?s.replace('/*RULES*/null',()=>rules):s;
    text=once(text,compile(read(path.join(original,'소스코드',file))),compile(read(path.join(root,'source/소스코드',file))),file);
  }
  text=text.replace('accept=".csv,.xlsx,.xls"','accept=".csv,.xlsx,.xls,.json"');
  text=text.replace('업로드 리뷰와 파일 목록은 이 브라우저에 자동 저장되어 새로고침하거나 다시 열어도 누적 보기로 복원됩니다. 같은 브라우저와 같은 대시보드 주소에서 열어 주세요. 브라우저의 사이트 데이터를 삭제하거나 ‘저장한 리뷰 모두 지우기’를 누르면 저장된 업로드 리뷰가 삭제됩니다.','공용 대시보드에서는 업로드 리뷰와 파일 목록을 Supabase에 저장하고 모든 PC가 같은 누적 데이터를 불러옵니다. ‘서버 새로고침’으로 바로 갱신할 수 있습니다. ‘공유 리뷰 모두 지우기’는 모든 PC의 공용 업로드 데이터를 삭제합니다. 로컬 대시보드에서는 이 브라우저에 저장합니다. ‘리뷰 백업 내보내기’로 받은 JSON 파일을 공용 대시보드에 올려 이전 데이터를 옮길 수 있습니다.');
  text=text.replace('브라우저에 자동 저장되며 새로고침하거나 다시 열면 누적 보기로 복원됨.','공용 대시보드의 업로드 리뷰는 Supabase에 저장되며 모든 PC에서 같은 누적 데이터로 복원됨.');
  fs.writeFileSync(path.join(root,'source',relative),text);
}
// The cloud adapter is loaded before the application bootstrap, never in local mode.
const index=path.join(root,'source/대시보드/index.html');
let html=read(index);html=once(html,'<script>\n// v18:','<script src="/shared-client.js"></script>\n<script>\n// v18:','cloud adapter');
html=html.replace('시안 v23 · 밥버거팀','공용 대시보드 · 밥버거팀');
fs.writeFileSync(index,html);
console.log('Synchronized cloud HTML and retained local-capable source.');
