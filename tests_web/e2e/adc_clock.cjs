const assert=require("node:assert/strict");
const {chromium}=require("playwright");
(async()=>{
 const browser=await chromium.launch({executablePath:process.env.CHROMIUM_PATH,args:["--no-sandbox","--disable-dev-shm-usage"]});
 try {
  const page=await browser.newPage();
  await page.addInitScript(()=>{
    window.adcCalls=[];
    const send=Worker.prototype.postMessage;
    Worker.prototype.postMessage=function(msg,...rest){
      if(msg.params?.method){window.adcCalls.push([performance.now(),msg.params.method,msg.params.args]);}
      return send.call(this,msg,...rest);
    };
  });
  await page.goto(process.argv[2]);await page.waitForSelector('[data-runtime-layer="2"]',{timeout:90000});
  await page.click('[data-plot-mode="off"]');
  await page.fill("[data-gd-ts]",".02");await page.fill("[data-gd-dur]","1.6");
  const setBias=async volts=>{await page.fill("[data-bench-bias]",String(volts));await page.locator("[data-bench-bias]").press("Tab");};
  await setBias(0);
  await page.click("[data-footer-cta]");await page.waitForFunction(()=>+document.querySelector("[data-sample-count]")?.dataset.sampleCount>=8);
  await setBias(4);
  await page.waitForSelector("[data-gd-stats]");
  const result=await page.evaluate(()=>({calls:window.adcCalls.map(v=>[v[0],v[1],v[2]?.u_bias]),data:window.__PYDAQ_VIRTUAL_LAB__.getState().artifacts["data.dat"]}));
  assert(!result.calls.some(c=>c[1]==="run_get_data"),"A deferred trace must not be acquired in advance");
  assert(result.calls.some(c=>c[1]==="acquisition_next"&&c[2]===0));
  assert(result.calls.some(c=>c[1]==="acquisition_next"&&c[2]===4));
  const y=result.data.trim().split(/\s+/).map(Number);
  assert.equal(y.length,81);assert(y.slice(0,7).every(v=>v<.15));assert(y.at(-1)>.5,"Later scans must respond to the new bias");
  await page.click("[data-footer-cta]");await page.waitForFunction(()=>+document.querySelector("[data-sample-count]")?.dataset.sampleCount>=4);
  await page.click("[data-sample-stop]");await page.waitForSelector("[data-sampled-operation]",{state:"detached"});
  assert(await page.evaluate(()=>window.adcCalls.some(c=>c[1]==="acquisition_stop")));
  await page.click('[data-plot-mode="realtime"]');
  await page.evaluate(()=>window.adcCalls=[]);
  await page.click("[data-footer-cta]");await page.waitForSelector("[data-gd-plot] canvas");
  await page.waitForFunction(()=>/Streaming sample (?:[5-9]|[1-9]\d+)/.test(document.querySelector("[data-gd-stream-msg]")?.textContent||""));
  const running=await page.evaluate(()=>window.adcCalls.map(c=>c[1]));
  assert(running.includes("acquisition_next")&&!running.includes("run_get_data"),"Real-time plots must draw from live scans, not a prerecorded array");
  await page.click("[data-stream-stop]");
  await page.waitForFunction(()=>/Stopped at sample/.test(document.querySelector("[data-gd-stream-msg]")?.textContent||""));
  const stopped=await page.evaluate(()=>({calls:window.adcCalls.map(c=>c[1]),timing:JSON.parse(window.__PYDAQ_VIRTUAL_LAB__.getState().artifacts["timing.json"])}));
  assert(stopped.calls.includes("acquisition_stop"));assert(!stopped.timing.complete);assert(stopped.timing.samples<81);
 } finally {await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
