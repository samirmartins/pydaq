const assert=require("node:assert/strict");
const {chromium}=require("playwright");
(async()=>{
 const browser=await chromium.launch({executablePath:process.env.CHROMIUM_PATH,args:["--no-sandbox","--disable-dev-shm-usage"]});
 try {
  const context=await browser.newContext(), page=await context.newPage();
  const received=[];
  let unavailable = "";
  await context.route(/^https:\/\/(?:pydaq\.org|www\.ni\.com)\//,route=>{
    received.push(route.request().url());
    if (route.request().url() === unavailable) return route.abort("internetdisconnected");
    return route.fulfill({status:200,contentType:"text/html",body:"<title>Intercepted external link</title>"});
  });
  await page.goto(process.argv[2]);const home="https://pydaq.org/",drivers="https://www.ni.com/en-us/support/downloads/drivers/download.ni-daqmx.html";
  async function checkLink(selector,url){
    const link=page.locator(selector);assert.equal(await link.getAttribute("href"),url);
    const [opened]=await Promise.all([context.waitForEvent("page"),link.click()]);
    await opened.waitForLoadState("domcontentloaded");assert.equal(opened.url(),url);
    assert.equal(received.at(-1),url);await opened.close();assert.equal(await page.getByRole("dialog").count(),0);
  }
  await checkLink('.pydaq-rail-logo',home);await checkLink('[data-tool-btn="docs"]',home);
  for(const family of ["arduino","nidaq"]){
    await page.selectOption("[data-family-select]",family);
    for(const [key,guide] of Object.entries({get:"data_acquisition",send:"signal_generation",step:"open_loop_experiment",model:"system_identification",pid:"pid_control",lqr:"lqr_control",ddc:"data_driven_control"})){
      await page.click(`[data-nav-op="${key}"]`);await checkLink("[data-help-btn]",home+guide+"_"+family+"/");
    }
  }
  // Help still makes a single keyboard-activated browser handoff offline.
  await page.click('[data-nav-op="model"]');
  await page.fill("[data-gm-ts]", ".1");
  unavailable = home + "system_identification_nidaq/";
  const failed = context.waitForEvent("requestfailed", request => request.url() === unavailable);
  const opened = context.waitForEvent("page");
  await page.locator("[data-help-btn]").press("Enter");
  const [request, failedTab] = await Promise.all([failed, opened]);
  assert.match(request.failure().errorText, /ERR_INTERNET_DISCONNECTED/);
  assert.equal(received.filter(url => url === unavailable).length, 2); // One online attempt above and one offline.
  await failedTab.close();
  assert.equal(await page.inputValue("[data-gm-ts]"), ".1");
  assert.equal(await page.getByRole("dialog").count(), 0);
  await checkLink('[data-tool-btn="hardware"]',drivers);await checkLink("[data-summary-hw-btn]",drivers);
  await page.setViewportSize({width:1000,height:720});await checkLink("[data-compact-hw]",drivers);
  await page.click("[data-virtual-diagnostics]");await page.waitForSelector("[data-hw-check]");
 } finally {await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
