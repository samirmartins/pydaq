const assert=require("node:assert/strict");
const {chromium}=require("playwright");
(async()=>{
 const browser=await chromium.launch({executablePath:process.env.CHROMIUM_PATH,args:["--no-sandbox","--disable-dev-shm-usage"]});
 try{
  const page=await browser.newPage();await page.goto(process.argv[2]);
  await page.waitForSelector('[data-runtime-layer="2"]',{timeout:90000});
  await page.click('[data-nav-op="step"]');
  await page.fill("[data-sr-ts]",".05");await page.fill("[data-sr-dur]","1.5");await page.fill("[data-sr-steptime]",".4");
  await page.click('[data-plot-mode="off"]');await page.check('[data-save-radio="no"]');
  await page.click("[data-footer-cta]");
  await page.waitForSelector("[data-step-save]");await page.waitForSelector("[data-step-settling]");
  await page.keyboard.press("Escape");
  assert(await page.evaluate(()=>window.__PYDAQ_VIRTUAL_LAB__.getState().lastStep?.time.length>0));
  await page.click("[data-reset-plant]");
  const report=await page.evaluate(async ()=>{
    const twin=window.__PYDAQ_VIRTUAL_LAB__;
    let blocked=false;
    try{await twin.engineCall("design_auto_prbs",{use_last_step:true});}catch(e){blocked=String(e).includes("Step Response");}
    const state=twin.getState();
    return {blocked,step:state.lastStep,rows:state.artifacts["time.dat"].trim().split("\n").length};
  });
  assert.deepEqual(report,{blocked:true,step:null,rows:30});
 }finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
