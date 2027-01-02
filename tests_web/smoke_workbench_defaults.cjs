const assert=require("node:assert/strict");
const {chromium}=require("playwright");

(async()=>{
  const browser=await chromium.launch({executablePath:process.env.CHROMIUM_PATH,headless:true,args:["--no-sandbox"]});
  try {
    const page=await browser.newPage({viewport:{width:1360,height:800}});
    await page.goto(process.argv[2]);
    await page.waitForSelector('[data-runtime-layer="1"],[data-runtime-layer="2"]',{timeout:60000});
    const value=name=>page.inputValue("[data-"+name+"]");
    await page.click('[data-nav-op="get"]');
    assert.equal(+await value("gd-dur"),10);
    await page.click('[data-nav-op="step"]');
    assert.equal(await page.locator("[data-sr-out] summary").innerText(),"D2");
    assert.equal(+await value("sr-steptime"),2);
    assert.equal(+await value("sr-dur"),10);
    assert.equal(await value("sr-ctype"),"P");
    assert(await page.isChecked("[data-sr-pid-no]") && await page.isDisabled("[data-sr-ctype]"));
    assert(!(await page.locator("[data-sr-ufinal]").isVisible()));
    for(const [a,b] of [["sr-in","sr-out"],["sr-stimulus","sr-adc"],["sr-ts","sr-dur"]]){
      const x=await page.locator("[data-"+a+"]").boundingBox(),y=await page.locator("[data-"+b+"]").boundingBox();
      assert(Math.abs(x.y-y.y)<3 && x.x<y.x);
    }
    await page.click('[data-nav-op="model"]');
    const box=sel=>page.locator(sel).boundingBox();
    const a=await box("[data-gm-in]"),b=await box("[data-gm-out]");
    assert(Math.abs(a.y-b.y)<3 && a.width/b.width>1.85 && a.width/b.width<2.05);
    assert(!(await page.locator("[data-gm-auto-select]").isVisible()));
    assert(!(await page.isVisible("[data-open-pareto]")) && !(await page.isVisible("[data-open-static-sweep]")));
    await page.check("[data-gm-multiobj]");
    assert(await page.isVisible("[data-open-pareto]") && await page.isVisible("[data-open-static-sweep]"));
    await page.uncheck("[data-gm-multiobj]");
    await page.click("[data-open-model-settings]");
    await page.check("[data-ms-offline]");await page.click("[data-ms-apply]");
    await page.fill("[data-gm-ts]",".04");await page.click("[data-open-model-settings]");
    assert(await page.isChecked("[data-ms-offline]"));
  } finally {await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
