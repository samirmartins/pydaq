const assert=require("node:assert/strict"),fs=require("node:fs/promises"),JSZip=require("jszip");
const {chromium}=require("playwright");
(async()=>{
 const browser=await chromium.launch({executablePath:process.env.CHROMIUM_PATH,args:["--no-sandbox","--disable-dev-shm-usage"]});
 try {
  for(const [family,save] of [["arduino",true],["nidaq",true],["arduino",false]]){
   const page=await browser.newPage();let downloaded=0;
   page.on("download",()=>downloaded++);
   await page.goto(process.argv[2]);await page.waitForSelector('[data-runtime-layer="2"]',{timeout:90000});
   await page.selectOption("[data-family-select]",family);
   await page.click('[data-nav-op="model"]');
   await page.fill("[data-gm-ts]",".05");await page.fill("[data-gm-dur]","4");await page.fill("[data-gm-start]","1");
   await page.click("[data-open-exc-preview]");await page.uncheck("[data-prbs-auto]");await page.click("[data-prbs-apply]");
   await page.check('[data-save-radio="'+(save?"yes":"no")+'"]');
   await page.click("[data-footer-cta]");
   await page.waitForFunction(()=>Number(document.querySelector("[data-sample-count]")?.dataset.sampleCount)>=4);
   const next=save?page.waitForEvent("download",{timeout:4000}):null;
   await page.click("[data-sample-stop]");
   if(next){
    const file=await next;assert.match(file.suggestedFilename(), /^system_identification_incomplete_\d{4}-\d{2}-\d{2}_\d{2}-\d{2}-\d{2}\.zip$/);
    const zip=await JSZip.loadAsync(await fs.readFile(await file.path()));
    const timing=JSON.parse(await zip.file("timing.json").async("string"));
    const times=(await zip.file("time.dat").async("string")).trim().split("\n").map(Number);
    assert.equal(times.length,timing.samples);assert.equal(timing.expected_samples,80);
    assert(!timing.complete&&!timing.valid);assert(times.at(-1)<1);assert(times.length>=4);
    for(const name of ["input.dat","output.dat"])assert.equal((await zip.file(name).async("string")).trim().split("\n").length,times.length);
   }
   await page.waitForSelector("[data-sampled-operation]",{state:"detached"});
   assert.equal(await page.locator("[data-gm-results], [data-offline-modal], [data-pareto-modal]").count(),0);
   assert.equal(downloaded,Number(save));
   if(save){
    await page.click("[data-footer-cta]");
    await page.waitForFunction(()=>Number(document.querySelector("[data-sample-count]")?.dataset.sampleCount)>=4);
    const failureFile=page.waitForEvent("download",{timeout:4500});
    void failureFile.catch(()=>{});
    await page.selectOption("[data-hw-fault]","disconnected");
    await page.locator('[data-footer-status][role="alert"]').filter({hasText:"Identification failed."}).waitFor({timeout:3500});
    assert.match(await page.locator("[data-gm-inline-err]").innerText(),/disconnected/i);
    const download=await failureFile;
    assert.match(download.suggestedFilename(), /^system_identification_incomplete_\d{4}-\d{2}-\d{2}_\d{2}-\d{2}-\d{2}\.zip$/);
    const zip=await JSZip.loadAsync(await fs.readFile(await download.path()));
    const timing=JSON.parse(await zip.file("timing.json").async("string"));
    assert(!timing.complete&&!timing.valid);assert(timing.samples>=4&&timing.samples<20);
    const read=async name=>(await zip.file(name).async("string")).trim().split(/\s+/).map(Number);
    const writes=await read("input_time.dat"),times=await read("time.dat");
    assert.equal(writes.length,timing.samples);assert.equal(times.length,timing.samples);
    assert.match(timing.error,/disconnected/i);
    assert(writes.every((t,i)=>Math.abs(t-i*.05)<1e-12));
    const edge=family==="arduino"?.05:0;
    assert(times.every((t,i)=>Math.abs(t-writes[i]-edge)<1e-12));
    assert.equal(await page.locator("[data-gm-results], [data-offline-modal], [data-pareto-modal]").count(),0);
    await page.selectOption("[data-hw-fault]","");
    assert(await page.locator("[data-footer-cta]").isEnabled());
   }
   await page.close();
  }
 }finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
