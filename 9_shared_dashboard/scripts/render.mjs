import fs from 'node:fs';
import path from 'node:path';
import { operationsTemplate } from './operations-template.mjs';
import { keywordTemplate } from './keyword-template.mjs';
import { highComplaintsTemplate } from './high-complaints-template.mjs';
const root=path.resolve(import.meta.dirname,'..'),src=path.join(root,'source/소스코드');
let t=highComplaintsTemplate(keywordTemplate(operationsTemplate(fs.readFileSync(path.join(src,'template.html'),'utf8'))));
for(const [marker,file]of [['DATA','data.json'],['RULES','rules18.json']]){const key='/*'+marker+'*/null';if(t.split(key).length!==2)throw Error('Expected one '+marker);t=t.replace(key,()=>fs.readFileSync(path.join(src,file),'utf8'));}
t=t.replace('<script>\n// v18:','<script src="/analysis-client.js"></script>\n<script src="/shared-client.js"></script>\n<script>\n// v18:');
if(!t.includes('src="/shared-client.js"'))throw Error('Missing shared adapter');
fs.writeFileSync(path.join(root,'source/대시보드/index.html'),'<!doctype html><html lang="ko"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>비비수산 리뷰 대시보드</title></head><body>'+t+'</body></html>');
console.log('Rendered shared dashboard from template and complete v26 data.');
