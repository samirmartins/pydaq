const assert=require("node:assert/strict");
const {chromium}=require("playwright");
(async()=>{
 const browser=await chromium.launch({executablePath:process.env.CHROMIUM_PATH,args:["--no-sandbox","--disable-dev-shm-usage"]});
 try{
  const page=await browser.newPage();await page.goto(process.argv[2]);
  await page.waitForSelector('[data-runtime-layer="2"]',{timeout:90000});
  await page.click('[data-nav-op="step"]');
  await page.fill("[data-sr-ts]",".05");await page.fill("[data-sr-dur]","4");
  await page.check('[data-save-radio="no"]');
  const action=page.locator("[data-footer-cta]");
  await action.focus();await page.keyboard.press("Enter");
  await page.waitForFunction(()=>/^Streaming sample [3-9]/.test(document.querySelector("[data-sr-stream-msg]")?.textContent??""));
  assert(await action.isDisabled(),"The workbench action is guarded while the experiment runs");
  await page.keyboard.press("Escape");
  await page.waitForSelector("[data-sr-stream-msg]",{state:"detached"});
  await page.waitForSelector("[data-footer-cta]:enabled");
  assert(await action.evaluate(el=>el===document.activeElement),"Restore the exact trigger even if the worker releases it after the modal closes");
 }finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
