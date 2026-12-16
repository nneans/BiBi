const assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path');
const {chromium}=require('C:/Program Files/WindowsApps/OpenAI.CodexPrimaryRuntime.v26-1116-1210-0_26.1116.1210.0_x64__3k8sg7r9htsxt/dependencies/node/node_modules/playwright');
const root=path.resolve(__dirname,'..'),url=process.env.BIBI_PREVIEW_URL||'http://127.0.0.1:52817';
const profileA=fs.mkdtempSync(path.join(root,'test-profile-a-')),profileB=fs.mkdtempSync(path.join(root,'test-profile-b-'));
const header='상품번호,상품명,구매자평점,리뷰상세내용,리뷰등록일,리뷰구분,리뷰글번호,전시상태';
const row=id=>`test-shared,공유 테스트 새우,5,테스트용 리뷰입니다. 신선하고 맛있어요.,2026.10.14.,일반,${id},정상`;
const csv=(name,ids)=>({name,mimeType:'text/csv',buffer:Buffer.from('\ufeff'+header+'\n'+ids.map(row).join('\n'))});
const contexts=[];const errors=[];
async function open(profile,actor){const context=await chromium.launchPersistentContext(profile,{executablePath:'C:/Program Files/Google/Chrome/Application/chrome.exe',headless:true,viewport:{width:1400,height:1000},extraHTTPHeaders:{'x-test-actor':actor},acceptDownloads:true});contexts.push(context);const page=context.pages()[0];page.on('pageerror',e=>errors.push(e.message));await page.goto(url+'/index.html#upload');if(await page.locator('#password').count()){await page.locator('#password').fill('preview-password');await page.getByRole('button',{name:'대시보드 열기'}).click();await ready(page);await page.goto(url+'/index.html#upload')}await ready(page);return{context,page};}
async function ready(page){await page.waitForFunction(()=>window.UPL&&document.querySelector('#fileIn')?.onchange);assert.equal(await page.evaluate(()=>UPL.sharedMode),true);}
async function upload(page,file,success=true){const before=await page.evaluate(()=>UPL.files.length);await page.locator('#fileIn').setInputFiles(file);await page.waitForFunction(({name,before})=>(UPL.files.length>before&&UPL.files.some(f=>f.name===name))||/읽기.*실패|저장.*실패/.test(document.querySelector('#upOut').textContent),{name:file.name,before},{timeout:60000});if(success){const state=await page.evaluate(name=>({accepted:UPL.files.some(f=>f.name===name),error:UPL.storageError,shown:document.querySelector('#upOut').textContent,files:UPL.files.map(f=>f.name)}),file.name);assert.ok(state.accepted,JSON.stringify(state))}else assert.match(await page.locator('#upOut').innerText(),/실패/);}
async function refresh(page){await page.evaluate(()=>{location.hash='#upload';document.querySelector('#upMsg').textContent=''});await page.locator('#upRefresh').click();await page.waitForFunction(()=>document.querySelector('#upMsg').textContent.includes('최신 리뷰'));}
async function main(){
  let a=await open(profileA,'test-PC-A'),b=await open(profileB,'test-PC-B');
  assert.equal(await a.page.evaluate(()=>UPL.stat().n),0,'test project must be empty before mutation');
  assert.equal(await b.page.evaluate(()=>UPL.stat().n),0);
  await upload(a.page,csv('pc-a.csv',['shared-a','shared-b']));
  await refresh(b.page);assert.equal(await b.page.evaluate(()=>UPL.stat().n),2,'PC B sees PC A uploads');
  await upload(b.page,csv('pc-b.csv',['shared-a','shared-b','shared-c']));
  assert.deepEqual(await b.page.evaluate(()=>({n:UPL.stat().n,added:UPL.files.at(-1).added,dup:UPL.files.at(-1).dup})),{n:3,added:1,dup:2});
  await refresh(a.page);assert.equal(await a.page.evaluate(()=>UPL.stat().n),3);
  console.log('PASS separate PC profiles share reviews and duplicate detection');
  await a.context.close();a=await open(profileA,'test-PC-A');assert.equal(await a.page.evaluate(()=>UPL.stat().n),3);
  console.log('PASS browser restart reloads central data');
  const large=csv('chunked.csv',Array.from({length:501},(_,i)=>'shared-batch-'+i));
  await a.page.route('**/api/shared/chunk',route=>{const body=route.request().postDataJSON();return body.index===1?route.fulfill({status:503,contentType:'application/json',body:JSON.stringify({error:'테스트 전송 중단'})}):route.continue()});
  await upload(a.page,large,false);await refresh(b.page);assert.equal(await b.page.evaluate(()=>UPL.stat().n),3,'incomplete upload must be invisible to other PCs');
  await a.page.unroute('**/api/shared/chunk');await upload(a.page,large);assert.equal(await a.page.evaluate(()=>UPL.stat().n),504);
  await refresh(b.page);assert.equal(await b.page.evaluate(()=>UPL.stat().n),504,'all pagination rows restored');
  console.log('PASS incomplete chunks are invisible; retry commits all rows and pagination works');
  await Promise.all([upload(a.page,csv('parallel-a.csv',['parallel-a'])),upload(b.page,csv('parallel-b.csv',['parallel-b']))]);
  await refresh(a.page);await refresh(b.page);assert.equal(await a.page.evaluate(()=>UPL.stat().n),506);assert.equal(await b.page.evaluate(()=>UPL.stat().n),506);
  console.log('PASS concurrent PCs cannot overwrite each other');
  const downloadPromise=a.page.waitForEvent('download');await a.page.locator('#upExport').click();const download=await downloadPromise;const backup=path.join(root,'tests','review-backup-test.json');await download.saveAs(backup);
  await a.page.screenshot({path:path.join(root,'tests','shared-dashboard.png'),fullPage:true});
  assert.equal(await a.page.locator('#upClear').isVisible(),false,'public UI has no clear-all action');
  const clearResult=await a.page.evaluate(async()=>{const r=await fetch('/api/shared/clear',{method:'POST',headers:{'Content-Type':'application/json'},body:'{}'});return r.status});
  assert.equal(clearResult,403,'calling clear directly is blocked too');
  await upload(a.page,{name:'review-backup-test.json',mimeType:'application/json',buffer:fs.readFileSync(backup)});assert.equal(await a.page.evaluate(()=>UPL.stat().n),506);
  await refresh(b.page);assert.equal(await b.page.evaluate(()=>UPL.stat().n),506);
  assert.equal(await a.page.evaluate(()=>UPL.build('cum').total),await a.page.evaluate(()=>BASE.total+506));
  console.log('PASS public clear-all denial, backup export/import and cumulative totals');
  assert.deepEqual(errors,[],'no app JavaScript errors');console.log('ALL SHARED SUPABASE BROWSER CHECKS PASSED');
}
main().catch(e=>{console.error(e);process.exitCode=1}).finally(async()=>{for(const context of contexts)await context.close().catch(()=>{})});
