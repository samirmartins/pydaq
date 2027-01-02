const assert=require("node:assert/strict"),fs=require("node:fs/promises"),JSZip=require("jszip");
const {chromium}=require("playwright");
(async()=>{
 const browser=await chromium.launch({executablePath:process.env.CHROMIUM_PATH,args:["--no-sandbox","--disable-dev-shm-usage"]});
 try{
  for(const op of ["step","model"]){
   const page=await browser.newPage();await page.goto(process.argv[2]);await page.waitForSelector('[data-runtime-layer="2"]',{timeout:90000});
   await page.click('[data-nav-op="'+op+'"]');await page.check('[data-save-radio="yes"]');await page.click('[data-plot-mode="off"]');
   if(op==="model"){
    await page.click("[data-open-exc-preview]");await page.uncheck("[data-prbs-auto]");await page.fill("[data-sig-bits]","5");await page.click("[data-prbs-apply]");
   }
   const prefix=op==="model"?"gm":"sr";
   await page.fill('[data-'+prefix+'-ts]',".02");await page.fill('[data-'+prefix+'-dur]',"2");
   if(op==="step")await page.fill("[data-sr-steptime]",".5");
   const download=page.waitForEvent("download",{timeout:10000});
   await page.click("[data-footer-cta]");const file=await download;
   assert.match(file.suggestedFilename(),op==="model" ? /^system_identification_\d{4}-\d{2}-\d{2}_\d{2}-\d{2}-\d{2}\.zip$/ : /^step_response_\d{4}-\d{2}-\d{2}_\d{2}-\d{2}-\d{2}\.zip$/);
   const archive=await JSZip.loadAsync(await fs.readFile(await file.path()));
   const timing=JSON.parse(await archive.file("timing.json").async("string"));
   const rows=async name=>(await archive.file(name).async("string")).trim().split("\n").filter(line=>line&&!line.startsWith("#"));
   assert(timing.samples>=24);assert.equal((await rows("time.dat")).length,timing.samples);
   assert.equal((await rows("input.dat")).length,timing.samples);assert.equal((await rows("output.dat")).length,timing.samples);
   if(op==="model"){
    assert.deepEqual(Object.keys(archive.files).sort(),["input.dat","input_time.dat","output.dat","time.dat","timing.json"]);
    assert.equal((await rows("input_time.dat")).length,timing.samples);
    assert.equal(Number((await rows("input_time.dat"))[0]),0);
    assert.equal(Number((await rows("time.dat"))[0]),.02);
   }
   await page.close();
  }
 }finally{await browser.close();}
})().catch(err=>{console.error(err);process.exitCode=1;});
