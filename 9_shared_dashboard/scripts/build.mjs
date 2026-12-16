import fs from 'node:fs';
import path from 'node:path';
import zlib from 'node:zlib';
import { createHash } from 'node:crypto';
import { decodeBaselineIndex } from '../worker/baseline-membership.mjs';
const root=path.resolve(import.meta.dirname,'..'),assetsRoot=path.join(root,'source/대시보드'),assets={};
let baseline=null,baselineRows=0;
const baselinePath=process.env.BIBI_BASELINE_INDEX_FILE;
if(baselinePath){
  const filename=fs.realpathSync(baselinePath),relative=path.relative(fs.realpathSync(root),filename);
  if(!path.isAbsolute(relative)&&relative!=='..'&&!relative.startsWith('..'+path.sep))throw Error('Keep the private baseline index outside the Git repository');
  const aggregate=fs.readFileSync(path.join(root,'source/소스코드/data.json'));
  const hash=bytes=>createHash('sha256').update(bytes).digest('hex');
  const total=JSON.parse(aggregate).total,encoded=fs.readFileSync(filename);
  const raw=zlib.gunzipSync(encoded,{maxOutputLength:44+total*8}),index=decodeBaselineIndex(raw);
  if(index.count!==total||index.aggregateHash!==hash(aggregate))throw Error('Baseline membership index does not match the rating aggregate');
  baseline={version:hash(raw),body:encoded.toString('base64')};baselineRows=index.count;
}else if(process.env.BIBI_REQUIRE_EXACT_BASELINE==='1'){
  throw Error('BIBI_BASELINE_INDEX_FILE is required for an exact baseline build');
}
await import('./render.mjs');
function visit(dir){for(const item of fs.readdirSync(dir,{withFileTypes:true})){const file=path.join(dir,item.name);if(item.isDirectory())visit(file);else{const name='/'+path.relative(assetsRoot,file).split(path.sep).join('/');const type=file.endsWith('.html')?'text/html; charset=utf-8':file.endsWith('.js')?'text/javascript; charset=utf-8':'application/json; charset=utf-8';assets[name]={type,body:zlib.gzipSync(fs.readFileSync(file),{level:9}).toString('base64')};}}}
visit(assetsRoot);
const handler=fs.readFileSync(path.join(root,'worker/handler.mjs'),'utf8');
const auth=fs.readFileSync(path.join(root,'worker/password.mjs'),'utf8').replaceAll('export async function','async function');
const analysis=fs.readFileSync(path.join(root,'worker/analysis.mjs'),'utf8').replaceAll('export async function','async function');
const correctionSource=fs.readFileSync(path.join(root,'worker/review-corrections.mjs'),'utf8').replaceAll('export async function','async function');
const corrections='const {reviewCorrectionsRoute,reviewCorrectionsWorkerRoute}=(()=>{\n'+correctionSource+'\nreturn {reviewCorrectionsRoute,reviewCorrectionsWorkerRoute};})();';
const membership=fs.readFileSync(path.join(root,'worker/baseline-membership.mjs'),'utf8').replace(/^export /gm,'').replace('/*PRIVATE_BASELINE_INDEX*/null',JSON.stringify(baseline));
const indexImport="import { baselineMembershipVersion, withBaselineMembership } from './baseline-membership.mjs';";
if(!handler.includes(indexImport))throw Error('Missing baseline membership integration in Worker');
const bundled=handler.replace("import { ASSETS } from './assets.mjs';",'const ASSETS = '+JSON.stringify(assets)+';').replace("import { passwordGate } from './password.mjs';",()=>auth).replace("import { workerAuthorization, analysisRoute, analysisAsset } from './analysis.mjs';",()=>analysis).replace("import { reviewCorrectionsRoute, reviewCorrectionsWorkerRoute } from './review-corrections.mjs';",()=>corrections).replace(indexImport,()=>membership);
fs.mkdirSync(path.join(root,'dist/server'),{recursive:true});fs.mkdirSync(path.join(root,'dist/.openai'),{recursive:true});
fs.writeFileSync(path.join(root,'dist/server/index.js'),bundled);fs.copyFileSync(path.join(root,'.openai/hosting.json'),path.join(root,'dist/.openai/hosting.json'));
console.log(JSON.stringify({assets:Object.keys(assets).length,workerBytes:Buffer.byteLength(bundled),compressedWorkerBytes:zlib.gzipSync(bundled).length,
  baselineMembership:baseline?'exact':'unavailable',baselineRows,baselineIndex:baseline?.version||null}));
