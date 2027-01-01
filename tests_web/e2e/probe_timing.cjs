const assert = require("node:assert/strict");
const {chromium} = require("playwright");
(async () => {
  const browser = await chromium.launch({executablePath:process.env.CHROMIUM_PATH, args:["--no-sandbox","--disable-dev-shm-usage"]});
  try {
    const page = await browser.newPage({viewport:{width:1360,height:800}});
    const errors=[];page.on("pageerror",e=>errors.push(String(e)));
    await page.goto(process.argv[2]);
    await page.waitForSelector('[data-runtime-layer="2"]',{timeout:90000});
    await page.click('[data-nav-op="ddc"]');
    assert.equal(await page.locator("[data-ddc-src]").inputValue(),"auto_prbs",
      "Hardware DDC should measure its step and design PRBS by default");
    await page.click("[data-footer-cta]");
    await page.evaluate(() => {
      window.probeStages=[];
      new MutationObserver(() => {
        const caption=document.querySelector("[data-probe-stage]")?.textContent;
        const stage=caption?.match(/^Step (\d) of 3/)?.[1];
        if(stage && window.probeStages.at(-1)!==stage)window.probeStages.push(stage);
      }).observe(document.body,{subtree:true,childList:true,characterData:true});
    });
    await page.click("[data-ddc-start]");
    await page.locator("[data-probe-stop]").waitFor();
    const probe=page.locator('[role="dialog"]').filter({has:page.locator("[data-probe-stop]")});
    const initial=await probe.boundingBox();
    assert.deepEqual([Math.round(initial.width),Math.round(initial.height)],[580,380]);
    assert.equal(await probe.getByText("Auto-designing PRBS — please wait").count(),1);
    assert.equal(await probe.locator(".pydaq-plot-toolbar").count(),0);
    const first=Date.now();
    await page.locator("[data-probe-continue]:enabled").waitFor({timeout:25000});
    assert.deepEqual(await page.evaluate(()=>window.probeStages),["1","2","3"]);
    assert.equal(await probe.getByText("Applied step",{exact:true}).count(),1);
    assert.equal(await probe.getByText("Measured output",{exact:true}).count(),1);
    assert.equal(await probe.locator('[aria-label="PWM (0–255)"]').count(),1);
    assert.equal(await probe.getByText(/will start automatically/).count(),0);
    const read=await page.locator("[data-probe-elapsed]").evaluate(el=>Number(el.dataset.probeElapsed));
    assert((Date.now()-first)/1000 >= read-.2, "The step probe must not outpace its measured clock");
    await page.waitForTimeout(275);
    assert(await page.isVisible("[data-probe-continue]"),"A completed probe requires manual dismissal");
    await page.click("[data-probe-continue]");
    // Drive the same solenoid experiment as the released workbench, not an isolated dialog.
    await page.goto(process.argv[2]);
    await page.waitForSelector('[data-runtime-layer="2"]',{timeout:90000});
    await page.click('[data-plant-btn="solenoid_hysteresis"]');
    await page.click('[data-nav-op="model"]');
    await page.fill("[data-gm-ts]", ".02");
    await page.fill("[data-gm-dur]", "4");
    await page.click("[data-open-model-settings]");
    await page.fill("[data-ms-ny]", "10");
    await page.click("[data-ms-apply]");
    await page.click("[data-footer-cta]");
    await page.locator("[data-probe-continue]:enabled").waitFor({timeout:25000});
    await page.click("[data-probe-continue]");
    await page.locator("[data-timing-keep]").waitFor();
    const choice = page.locator('[role="dialog"]').filter({has:page.locator("[data-timing-keep]")});
    assert(await choice.locator("button").evaluateAll(buttons=>buttons.every(b=>b.scrollHeight<=b.clientHeight && b.scrollWidth<=b.clientWidth)), "All timing actions must fit");
    const box = await choice.boundingBox();
    assert.deepEqual([Math.round(box.width),Math.round(box.height)],[620,315]);
    assert.deepEqual(await choice.locator("th").allTextContents(),["Parameter","Your setting","Suggested by PYDAQ"]);
    const cells=await choice.locator("tbody tr").evaluateAll(rows=>rows.map(row=>[...row.cells].map(c=>c.textContent)));
    assert.deepEqual(cells[0],["Sample period (Ts)","0.02 s","0.005 s"]);
    // Fixed Arduino identification reserves two alignment scans in addition to the 2.555 s PRBS.
    assert.deepEqual(cells[1],["Session duration","4 s","2.595 s"]);
    assert.deepEqual(cells[2],["PRBS (Bits / Tb_var)","—","9 bits / 1 sample (0.005 s/bit)"]);
    assert.match(await choice.innerText(),/Measured plant dynamics · τ = [0-9.]+ s · Settling time = [0-9.]+ s/);
    assert.deepEqual(await choice.locator("button").allTextContents(),["Cancel","Keep my settings","Use suggested and continue"]);
    await page.keyboard.press("Escape");
    assert.equal(await page.locator("[data-sampled-operation]").count(),0,"Cancelling must not begin acquisition");
    assert.deepEqual(errors,[]);
    console.log(JSON.stringify({probeSeconds:read}));
  } finally {await browser.close();}
})().catch(e=>{console.error(e);process.exit(1);});
