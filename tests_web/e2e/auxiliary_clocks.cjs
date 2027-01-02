const assert = require('node:assert/strict');
const { chromium } = require('playwright');

(async () => {
  const browser = await chromium.launch({executablePath: process.env.CHROMIUM_PATH, args:['--no-sandbox','--disable-dev-shm-usage']});
  try {
    const page = await browser.newPage();
    await page.addInitScript(() => {
      const send = Worker.prototype.postMessage;
      window.starts = {};
      Worker.prototype.postMessage = function(msg, ...args) {
        if (['live_start','static_start','prepare_offline_recording','run_pareto_analysis','pareto_test'].includes(msg?.params?.method))
          window.starts[msg.params.method] = performance.now();
        if(msg?.params?.method==="live_next"){
          const observe=({data})=>{
            if(data.id!==msg.id)return;
            this.removeEventListener("message",observe);
            const time=data.result?.result?.recording?.time;
            if(time?.length)window.workerLead=Math.max(window.workerLead??0,time.at(-1)*1000-(performance.now()-starts.live_start));
          };this.addEventListener("message",observe);
        }
        return send.call(this, msg, ...args);
      };
    });
    await page.goto(process.argv[2]);
    await page.waitForSelector('[data-runtime-layer="2"]', {timeout:45000});
    // Keep the timing test's sensor noise below the 25 mV settling tolerance (50 dB).
    await page.fill("#bench-noise", "11");
    await page.click('[data-nav-op=model]');
    await page.click('[data-open-exc-preview]'); await page.uncheck('[data-prbs-auto]'); await page.click('[data-prbs-apply]');
    await page.check('[data-gm-multiobj]'); await page.click('[data-open-static-sweep]');
    await page.waitForFunction(() => /· [1-9]\d* of/.test(document.querySelector('[data-sweep-output]')?.textContent));
    const hold = await page.evaluate(() => performance.now() - starts.static_start);
    assert(hold >= 790, 'No stable operating point before its 0.8 s minimum hold; got '+hold+' ms');
    await page.click('[data-sweep-stop]');
    assert.equal(await page.evaluate(()=>window.__PYDAQ_VIRTUAL_LAB__.getState().lastStaticSweep), null);
    await page.uncheck('[data-gm-multiobj]'); await page.fill('[data-gm-ts]','0.15');
    await page.selectOption('[data-gm-mode]','live'); await page.click('[data-footer-cta]');
    await page.waitForFunction(() => {
      const line = document.querySelector('[data-live-stream-msg]')?.textContent || '';
      const n = parseInt(line); if (!n) return false;
      window.liveMeasure = [n, performance.now()-starts.live_start]; return true;
    }, undefined, {polling:10});
    const [n,wall] = await page.evaluate(()=>window.liveMeasure);
    assert(wall + 8 >= n*150, 'Do not publish a confirmed Arduino pair before its device timestamp: '+[n,wall]);
    assert((await page.evaluate(()=>window.workerLead))<=8,"Do not advance the worker's physical plant before its sample timestamp");
    await page.click('[data-live-stop]');
    await page.selectOption('[data-gm-mode]','fixed'); await page.fill('[data-gm-ts]','0.025');
    await page.fill('[data-gm-dur]','2'); await page.check('[data-gm-multiobj]');
    await page.click('[data-open-pareto]');
    await page.selectOption('[data-pareto-source]', 'poly');
    await page.click('[data-setup-apply]');
    await page.click('[data-footer-cta]');
    await page.waitForFunction(() => Number(document.querySelector('[data-sample-count]')?.dataset.sampleCount)>0, undefined,{timeout:6000});
    const collection = page.locator('[role=dialog] [data-sampled-operation]');
    assert(await collection.locator('canvas').isVisible());
    assert.match(await collection.innerText(), /Applied input[\s\S]*Measured output/);
    assert.equal(await page.locator('[data-pareto-test]:enabled, [data-pareto-fit]').count(), 0);
    assert.equal(await page.evaluate(()=>starts.pareto_test), undefined, 'Reserved data cannot be scored during collection');
    assert.equal(await page.evaluate(()=>starts.run_pareto_analysis), undefined, 'Do not fit a model before collecting the requested recording');
    await page.click('[data-sample-stop]'); await page.waitForFunction(()=>!document.querySelector('[data-sampled-operation]'));
    assert.equal(await page.evaluate(()=>starts.run_pareto_analysis), undefined);
    assert.equal(await page.evaluate(()=>starts.pareto_test), undefined, 'Stopping cannot score the reserved data');
    console.log(JSON.stringify({firstStableMs:hold,liveSamples:n,liveMs:wall,paretoStoppedBeforeFit:true}));
  } finally { await browser.close(); }
})().catch(err=>{console.error(err);process.exitCode=1;});
