const assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path'),zlib=require('node:zlib'),crypto=require('node:crypto');
const {chromium}=require('C:/Program Files/WindowsApps/OpenAI.CodexPrimaryRuntime.v26-1116-1210-0_26.1116.1210.0_x64__3k8sg7r9htsxt/dependencies/node/node_modules/playwright');
const origin=process.env.BIBI_PREVIEW_URL,mode=process.env.BIBI_TEST_MODE||'disconnected',root=path.resolve(__dirname,'..'),errors=[];
const auth={'authorization':'Bearer '+'isolated-test-worker-token-'.repeat(3),'content-type':'application/json'};
async function post(route,body){const r=await fetch(origin+'/api/analysis/worker/'+route,{method:'POST',headers:auth,body:JSON.stringify(body)});const v=await r.json();assert.equal(r.status,200,JSON.stringify(v));return v;}
(async()=>{
  const browser=await chromium.launch({executablePath:'C:/Program Files/Google/Chrome/Application/chrome.exe',headless:true});
  try{
    const contexts=[],pages=[];
    for(let i=0;i<2;i++){const c=await browser.newContext({viewport:{width:1440,height:1000}}),p=await c.newPage();contexts.push(c);pages.push(p);p.on('pageerror',e=>errors.push(e.message));await p.goto(origin);await p.locator('#password').fill('preview-password');await p.getByRole('button',{name:'대시보드 열기'}).click();await p.waitForFunction(()=>window.UPL&&window.BIBI_ANALYSIS&&document.querySelector('#modelAlerts')?.textContent.includes('검토 대상')); }
    const p=pages[0];
    assert.equal((await contexts[0].request.post(origin+'/api/analysis/worker/claim',{data:{worker:'viewer'}})).status(),401);
    if(mode==='disconnected'){
      assert.match(await p.locator('#analysisSummary').innerText(),/PC 미연결/);
      await p.locator('a[href="#upload"]').first().click();await p.locator('#fileIn').waitFor({state:'attached'});
      const header='상품번호,상품명,구매자평점,리뷰상세내용,리뷰등록일,리뷰구분,리뷰글번호,관련리뷰글번호,전시상태';
      const raw='처음엔 좋았어요.\n한달 뒤엔 식감이 아쉬워요.';
      const csv=header+'\n4320235869,새우,5,신선해서 좋았어요,2026.11.17.,일반,daily-meta-parent,,정상\n4320235869,새우,2,"'+raw+'",2026.11.17.,한달사용,daily-meta-follow,daily-meta-parent,정상\n';
      await p.locator('#fileIn').setInputFiles({name:'daily-linkage.csv',mimeType:'text/csv',buffer:Buffer.from('\ufeff'+csv)});
      await p.waitForFunction(()=>UPL.rows.has('#daily-meta-follow'),null,{timeout:60000});
      const saved=await p.evaluate(()=>UPL.rows.get('#daily-meta-follow'));
      assert.equal(saved.raw_txt,raw);assert.equal(saved.related_review_id,'daily-meta-parent');assert.equal(saved.review_id,'daily-meta-follow');assert.equal(saved.txt,raw.replace(/\s+/g,' '));
      await pages[1].evaluate(()=>UPL.refresh());assert.equal(await pages[1].evaluate(()=>UPL.rows.get('#daily-meta-follow').related_review_id),'daily-meta-parent');
      assert.equal(await p.locator('#upClear').isVisible(),false);
      await p.setViewportSize({width:390,height:844});assert.equal(await p.evaluate(()=>document.documentElement.scrollWidth>innerWidth),false);
      await p.screenshot({path:path.join(__dirname,'daily-analysis-status.png'),fullPage:true});
      console.log('PASS disconnected status, viewer/worker isolation, raw multiline+purchase linkage upload, cross-PC persistence and mobile');
    }else{
      const claim=await post('claim',{worker:'isolated-fixture'});assert.ok(claim.run_id);
      const read=n=>JSON.parse(fs.readFileSync(path.join(root,'source/대시보드',n),'utf8'));
      const base=read('mdl.json'),original=read('asp.json'),pid=original.order[0],until='2026-11-17';
      const mdl={...base,until,recent:['2026-08','2026-09','2026-10'],p:{[pid]:base.p[pid]},rising:[],highest:[[pid,base.p[pid].r]],groups:[],aspects:[]};
      const asp={...original,p:{[pid]:original.p[pid]},order:[pid],shard:{[pid]:0}};
      const fixtures={'/mdl.json':mdl,'/asp.json':asp,'/m/s00.json':{[pid]:{n:1,cl:[],nd:[[0,0,-1,0,0,'연결 시험',['연결 시험'],[]]],q:[],until,rm:mdl.recent,bm:[],base:'earlier'}},'/mk/s00.json':{[pid]:{n:[],p:[]}},'/fl/s00.json':{[pid]:{u:[[[]]],g:{}}}};
      const manifest=[];
      for(const [asset,data]of Object.entries(fixtures)){
        const bytes=zlib.gzipSync(JSON.stringify(data)),sha=crypto.createHash('sha256').update(bytes).digest('hex');
        await post('asset',{run_id:claim.run_id,path:asset,index:0,total:1,sha256:sha,body:bytes.toString('base64')});manifest.push({path:asset,total:1,sha256:sha});
      }
      const body={run_id:claim.run_id,manifest,meta:{until,source_commit:'ea4bcfa6a872213e9fefb3a16fd2d19244a22f02',checkpoint_id:'484fc725cf460e91da44f1f27da23de699293da05a21f64d822d49e6c4830d96',products:1,review_count:claim.review_count}};
      const before=await contexts[0].request.get(origin+'/api/analysis/status');assert.equal((await before.json()).live_run,null);
      assert.equal((await post('publish',body)).published,true);assert.equal((await post('publish',body)).idempotent,true);
      for(const page of pages){
        await page.evaluate(()=>BIBI_ANALYSIS.refresh());await page.waitForFunction(()=>document.querySelector('#mdProductCount').textContent==='1');
        assert.equal(await page.evaluate(()=>BIBI_ANALYSIS.snapshot),claim.run_id);assert.match(await page.locator('#analysisSummary').innerText(),/반영 완료/);
        await page.locator('a[data-v="ai"]').click();await page.waitForFunction(()=>document.querySelector('#mdPeriod').textContent.includes('2026.11.17'));
      }
      await p.reload();await p.waitForFunction(()=>document.querySelector('#mdProductCount')?.textContent==='1');
      console.log('PASS isolated staged snapshot remains invisible until atomic publication; two PCs automatically switch consistent run; retry and reload succeed');
    }
    assert.deepEqual(errors,[]);
  }finally{await browser.close();}
})().catch(e=>{console.error(e);console.error('Browser errors',errors);process.exitCode=1});
