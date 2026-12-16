const assert=require('node:assert/strict'),path=require('node:path');
const {chromium}=require('C:/Program Files/WindowsApps/OpenAI.CodexPrimaryRuntime.v26-1116-1210-0_26.1116.1210.0_x64__3k8sg7r9htsxt/dependencies/node/node_modules/playwright');
const url=process.env.BIBI_PREVIEW_URL,errors=[];
(async()=>{
  const browser=await chromium.launch({executablePath:'C:/Program Files/Google/Chrome/Application/chrome.exe',headless:true});
  try{
    const context=await browser.newContext({viewport:{width:1440,height:1100}}),p=await context.newPage();p.on('pageerror',e=>errors.push(e.message));
    await p.goto(url);assert.equal(await p.locator('#password').count(),1);
    assert.equal((await context.request.get(url+'/mdl.json')).status(),401);
    await p.locator('#password').fill('preview-password');await p.getByRole('button',{name:'대시보드 열기'}).click();
    await p.waitForFunction(()=>window.UPL&&document.querySelector('#modelAlerts')?.textContent.includes('검토 대상'),null,{timeout:45000});
    assert.deepEqual(errors,[]);
    assert.equal(await p.locator('#d1').inputValue(),'2025-01-01');assert.equal(await p.locator('#d2').inputValue(),'2026-10-13');
    assert.match(await p.locator('#modelAlerts').innerText(),/295/);assert.equal(await p.locator('[data-model-pid]').count(),11);
    assert.equal(await p.locator('#prodSel option').count(),539);
    await p.locator('a[data-v="alert"]').click();await p.locator('#alNote').waitFor({state:'visible'});assert.match(await p.locator('#alTiles').innerText(),/긴급.\s*0/);
    await p.getByRole('button',{name:'최근 90일',exact:true}).click();
    const star=await p.locator('#alTiles').innerText();assert.match(star,/긴급.\s*4/);assert.match(star,/주의.\s*37/);assert.match(star,/검토한 상품\s*144/);
    await p.screenshot({path:path.join(__dirname,'v27-alerts.png'),fullPage:true});
    await p.locator('a[data-v="detail"]').click();await p.locator('#prodSelQ').fill('새우');assert.equal(await p.locator('#prodSelL li[role="option"]').count(),84);assert.ok(await p.locator('#prodSelL mark').count()>0);
    await p.locator('#prodSelL li[role="option"]').last().click();assert.match(await p.locator('#dAI').innerText(),/최종 모델/);assert.ok(!(await p.locator('#dAI').innerText()).includes('v3'));
    await p.locator('#themeBtn').click();assert.equal(await p.locator('html').getAttribute('data-theme'),'dark');
    await p.locator('a[data-v="aspects"]').click();await p.waitForFunction(()=>document.querySelector('#asDef').textContent.includes('Wilson'));
    await p.locator('a[data-v="ai"]').click();await p.waitForFunction(()=>document.querySelector('#mdCat tbody tr'));
    const total=await p.locator('#mdCat tbody tr').evaluateAll(rows=>rows.reduce((s,r)=>s+Number(r.children[2].textContent.replace(/\D/g,'')),0));assert.equal(total,962078);
    await p.locator('a[data-v="insight"]').click();await p.locator('[data-view="insight"]').waitFor({state:'visible'});assert.match(await p.locator('#insSum').innerText(),/AI 모델 기준/);
    const horizontal=await p.evaluate(()=>document.documentElement.scrollWidth>innerWidth);assert.equal(horizontal,false);
    await p.setViewportSize({width:390,height:844});await p.locator('a[data-v="alert"]').click();assert.equal(await p.evaluate(()=>document.documentElement.scrollWidth>innerWidth),false);
    await p.getByRole('button',{name:'잠금',exact:true}).click();await p.waitForSelector('#password');assert.equal((await context.request.get(url+'/mdl.json')).status(),401);
    assert.deepEqual(errors,[]);console.log('PASS v27 defaults, 539 search/84 shrimp, 4/37/144 star alerts, 11/295 AI alerts, theme, final-model detail/category/summary, mobile and logout');
  }finally{await browser.close()}
})().catch(e=>{console.error(e);console.error('Browser errors:',errors);process.exitCode=1});


