const assert = require("node:assert/strict");
const {chromium} = require("playwright");

(async () => {
  const b=await chromium.launch({executablePath:process.env.CHROMIUM_PATH,args:["--no-sandbox","--disable-dev-shm-usage"]});
  try {
    const p=await b.newPage();
    await p.goto(process.argv[2]); await p.waitForSelector('[data-runtime-layer="2"]',{timeout:60000});
    await p.click('[data-nav-op="step"]');
    const ai=p.locator("[data-sr-in]"),ao=p.locator("[data-sr-out]");
    assert.equal(await ai.locator("input").count(),6,"Every available input must be independently selectable");
    for (const [menu, pin] of [[ai,"A1"],[ao,"D3 (PWM)"]]) {
      await menu.locator("summary").click(); await menu.getByRole("checkbox",{name:pin,exact:true}).check(); await menu.locator("summary").click();
    }
    const run=p.locator("[data-footer-cta]");
    await p.check("[data-sr-pid-yes]"); assert(await run.isDisabled(),"Ziegler–Nichols requires one input and one output");
    await p.check("[data-sr-pid-no]"); assert(await run.isEnabled());
    await p.fill("[data-sr-ts]","0.05"); await p.fill("[data-sr-dur]","1"); await p.fill("[data-sr-steptime]","0.2");
    await p.click('[data-plot-mode="end"]'); await run.click(); await p.waitForSelector(".release-standard-plot canvas");
    const labels=await p.locator(".release-standard-plot .legend-toggle").allTextContents();
    assert.deepEqual(labels,["Output - (A0)","Output - (A1)","Input - (D2)","Input - (D3)"]);
    assert.equal(await p.evaluate(()=>window.__PYDAQ_VIRTUAL_LAB__.getState().lastStep),null,"A multichannel run cannot implicitly seed a SISO design");
    await p.getByRole("button",{name:"More plot options"}).click();
    const [download]=await Promise.all([p.waitForEvent("download"),p.click("[data-step-save]")]);
    await download.saveAs(process.argv[3]); await p.keyboard.press("Escape");
    await p.selectOption("[data-sr-stimulus]","sine");
    assert.equal(await ao.locator("summary").innerText(),"D3 (PWM)");
    assert.equal(await ao.getByRole("checkbox",{includeHidden:true}).count(),6);
    await p.selectOption("[data-family-select]","nidaq");
    assert.equal(await ai.locator("input").count(),4);
    await p.selectOption("[data-sr-term]","RSE"); assert.equal(await ai.locator("input").count(),8);
  } finally {await b.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
