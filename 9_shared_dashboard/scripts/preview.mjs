// Test-only preview. It cannot call production RPCs: every DB request is rewritten
// to the bibi_test_* namespace and authenticated with its separate test token.
import http from 'node:http';
import fs from 'node:fs';
import { pathToFileURL } from 'node:url';
const workerFile=new URL('../dist/server/index.js',import.meta.url);let worker,workerVersion;
async function currentWorker(){const version=fs.statSync(workerFile).mtimeMs;if(version!==workerVersion){worker=(await import(pathToFileURL(workerFile.pathname.replace(/^\/([A-Za-z]:)/,'$1')).href+'?v='+version)).default;workerVersion=version;}return worker;}
let config;
const nativeFetch=globalThis.fetch;
globalThis.fetch=async(input,options)=>{
  const url=new URL(typeof input==='string'?input:input.url);
  if(url.origin!==config.SUPABASE_URL||!url.pathname.startsWith('/rest/v1/rpc/bibi_'))throw Error('Preview request outside isolated test namespace');
  url.pathname=url.pathname.replace('/rpc/bibi_','/rpc/bibi_test_');
  const result=await nativeFetch(url,options);
  if(!result.ok){const error=await result.clone().json().catch(()=>({}));console.error('Isolated RPC error',url.pathname,result.status,String(error.code||''),String(error.message||'').replaceAll(config.BIBI_API_TOKEN,'[redacted]'));}
  return result;
};
if(process.stdin.isTTY)process.stdin.setRawMode(true);
process.stdout.write('READY_FOR_TEST_CONFIG (input hidden)\n');
let input='';process.stdin.setEncoding('utf8');
process.stdin.on('data',async text=>{
  if(config)return;input+=text;if(!/[\r\n]/.test(input))return;
  try{
    config=JSON.parse(input.trim());input='';process.stdin.pause();
    const server=http.createServer(async(req,res)=>{
      try{
        const parts=[];for await(const part of req)parts.push(part);
        const headers=new Headers(req.headers);headers.set('oai-authenticated-user-id',req.headers['x-test-actor']||'preview-owner');
        const request=new Request('http://127.0.0.1:'+server.address().port+req.url,{method:req.method,headers,body:['GET','HEAD'].includes(req.method)?undefined:Buffer.concat(parts)});
        const response=await (await currentWorker()).fetch(request,config,{});res.writeHead(response.status,Object.fromEntries(response.headers));res.end(Buffer.from(await response.arrayBuffer()));
      }catch{res.writeHead(500);res.end('Preview request failed');}
    });
    server.listen(0,'127.0.0.1',()=>console.log('PREVIEW_URL=http://127.0.0.1:'+server.address().port));
  }catch{console.error('Invalid preview configuration');process.exitCode=1;}
});
