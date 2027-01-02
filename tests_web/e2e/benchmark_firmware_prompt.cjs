const assert=require("node:assert/strict");
const {chromium}=require("playwright");
(async()=>{
 const browser=await chromium.launch({executablePath:process.env.CHROMIUM_PATH,args:["--no-sandbox","--disable-dev-shm-usage"]});
 try{
  const page=await browser.newPage();await page.goto(process.argv[2]);
  await page.waitForSelector('[data-runtime-layer="2"]',{timeout:90000});
  await page.check("[data-extra-arduinos]");
  await page.selectOption("[data-hw-fault]","missing_firmware");
  await page.click('[data-tool-btn="benchmark"]');
  const port=await page.locator("#bm-dev option").filter({hasText:"COM3"}).getAttribute("value") || await page.locator("#bm-dev option").filter({hasText:"COM3"}).textContent();
  await page.selectOption("#bm-dev",port);
  const ask=page.getByRole("dialog",{name:"Arduino firmware"});
  await page.click("[data-bench-start]");
  await ask.waitFor({timeout:3000});
  assert.match(await ask.innerText(),/PyDAQ could not detect compatible firmware on COM3/);
  assert.equal(await page.evaluate(()=>document.activeElement.textContent),"No");
  await page.keyboard.press("Enter");
  await ask.waitFor({state:"detached"});
  assert.equal(await page.locator("#hw-port").count(),0);
  assert.equal(await page.locator("#bm-dev").inputValue(),port);
  await page.click("[data-bench-start]");await ask.waitFor({timeout:3000});
  await ask.getByRole("button",{name:"Yes"}).click();
  await page.locator("#hw-port").waitFor({timeout:3000});
  assert.equal(await page.locator("#hw-port").inputValue(),port);
  assert.match(await page.locator("[data-device-target]").textContent(),/COM3/);
  await page.keyboard.press("Escape");await page.locator("#hw-port").waitFor({state:"detached"});
  assert.equal(await page.locator("#bm-dev").inputValue(),port);
  assert.match(await page.locator("[data-bm-status]").textContent(),/select Start to retry/i);
 }finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
