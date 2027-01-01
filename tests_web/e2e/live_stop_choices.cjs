const assert=require("node:assert/strict");
const {chromium}=require("playwright");
(async()=>{
 const browser=await chromium.launch({executablePath:process.env.CHROMIUM_PATH,args:["--no-sandbox","--disable-dev-shm-usage"]});
 try{
  const page=await browser.newPage({viewport:{width:1360,height:800}});
  await page.goto(process.argv[2]);await page.waitForSelector('[data-runtime-layer="2"]',{timeout:90000});
  await page.click('[data-nav-op="model"]');await page.click("[data-open-exc-preview]");
  await page.uncheck("[data-prbs-auto]");await page.fill("[data-sig-bits]","3");await page.fill("[data-sig-tb]","1");await page.click("[data-prbs-apply]");
  await page.selectOption("[data-gm-mode]","live");await page.fill("[data-gm-ts]",".02");
  const start=()=>page.click("[data-footer-cta]");
  const enough=()=>page.waitForFunction(()=>parseInt(document.querySelector("[data-live-stream-msg]")?.textContent)>15);
  const question=page.getByRole("dialog",{name:"Live acquisition stopped",exact:true});
  async function stopWithData(text){
   await start();await enough();await page.click("[data-live-stop]");
   await page.waitForSelector("[data-live-modal]",{state:"detached"});
   assert(await question.isVisible(), "Stop with enough samples must offer an exploratory follow-up");
   assert.match(await question.innerText(),text);
   assert(await question.getByRole("button",{name:"No",exact:true}).evaluate(el=>document.activeElement===el));
  }
  await start();await page.click("[data-live-stop]");assert.equal(await question.count(),0,"No samples, no follow-up");
  await stopWithData(/Select a model offline\?/);await page.keyboard.press("Enter");
  assert.equal(await page.locator("[data-offline-modal]").count(),0);
  await stopWithData(/Select a model offline\?/);await question.getByRole("button",{name:"Yes",exact:true}).click();
  assert.match(await page.innerText("[data-offline-independence]"),/Exploratory/);await page.keyboard.press("Escape");
  await page.check("[data-gm-multiobj]");await page.click("[data-open-pareto]");
  await page.selectOption("[data-pareto-source]","poly");await page.click("[data-setup-apply]");
  await stopWithData(/Build the complete Pareto front\?/);await page.keyboard.press("Escape");
  assert.equal(await page.locator("[data-pareto-setup]").count(),0);
  await stopWithData(/Build the complete Pareto front\?/);await question.getByRole("button",{name:"Yes",exact:true}).click();
  await page.waitForSelector("[data-pareto-setup]");await page.click("[data-setup-apply]");
  assert.match(await page.innerText("[data-pareto-modal]"),/Exploratory recording/);
 }finally{await browser.close();}
})().catch(err=>{console.error(err);process.exitCode=1;});
