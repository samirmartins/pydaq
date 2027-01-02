const assert=require("node:assert/strict");
const {chromium}=require("playwright");
const selectSinglePin=require("./select_single_pin.cjs");

async function checkStepAlignment(page, family, mode) {
  await page.selectOption("[data-family-select]", family);
  await page.click('[data-nav-op="step"]');
  await page.check('[data-save-radio="no"]');
  await page.click(`[data-plot-mode="${mode}"]`);
  await page.fill("#bench-noise", "0");
  if (family === "arduino") await selectSinglePin(page.locator("[data-sr-out]"), "D3 (PWM)");
  await page.fill("[data-sr-ts]", ".05");
  await page.fill("[data-sr-dur]", "1");
  await page.fill("[data-sr-steptime]", ".5");
  await page.click("[data-footer-cta]");
  await page.waitForSelector("[data-step-settling]");
  const dialog = page.locator(".release-standard-plot");
  await dialog.locator("[data-plot-reset]").click();
  await dialog.locator("[data-plot-crosshair-btn]").click();
  // With a 0..1 s viewport the exact middle is the write boundary. The
  // crosshair uses the same time and voltage vectors as the drawn curves.
  const box = await dialog.locator(".u-over").boundingBox();
  await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2);
  await dialog.locator("[data-plot-crosshair]:not(:empty)").waitFor({state:"attached"});
  const text = await dialog.locator("[data-plot-crosshair]").innerText();
  assert.match(text, /x 0\.5000.*Input - .* 5\.000000/, family+" "+mode+": "+text);
  const raw = await page.evaluate(() => window.__PYDAQ_VIRTUAL_LAB__.getState().lastStep);
  assert.equal(raw.step_time_s, .5);
  const edge = raw.input.findIndex(v => v > 0);
  assert.equal(raw.time[edge], family === "arduino" ? .55 : .5);
  assert(raw.output[raw.time.indexOf(.5)] < .01);
  assert(raw.output[raw.time.indexOf(.55)] > 1);
  assert.match(await dialog.locator("[data-plot-statusbar]").innerText(), new RegExp("Samples "+raw.time.length+" "));
  await page.keyboard.press("Escape");
}
(async()=>{
 const browser=await chromium.launch({executablePath:process.env.CHROMIUM_PATH,args:["--no-sandbox","--disable-dev-shm-usage"]});
 try {
  const page=await browser.newPage();
  await page.addInitScript(()=>{
   const send=Worker.prototype.postMessage;
   Worker.prototype.postMessage=function(msg,...args){
    const method=msg?.params?.method;
    if(method&&["run_step_response","output_start","output_next","output_stop"].includes(method)){
     window.outputChecks.push([performance.now(),method,msg.params.args.count??0]);
    }
    return send.call(this,msg,...args);
   };
   window.outputChecks=[];
  });
  await page.goto(process.argv[2]);await page.waitForSelector('[data-runtime-layer="2"]',{timeout:90000});
  for(const family of ["arduino","nidaq"])for(const mode of ["off","end","realtime"]){
   await page.selectOption("[data-family-select]",family);await page.click('[data-nav-op="step"]');
   await page.click('[data-plot-mode="'+mode+'"]');await page.fill("[data-sr-ts]",".05");
   await page.fill("[data-sr-dur]","2");
   await page.fill("[data-sr-steptime]",".65");
   await page.evaluate(()=>window.outputChecks=[]);
   await page.click("[data-footer-cta]");
   await page.waitForFunction(()=>window.outputChecks.length>0);
   assert.equal((await page.evaluate(()=>window.outputChecks[0]))[1],"output_start","Do not run all writes before elapsed time");
   if(mode==="realtime"){
    await page.waitForFunction(()=>/Streaming sample (?:[4-9]|[1-9]\d+)/.test(document.querySelector("[data-sr-stream-msg]")?.textContent??""));
    await page.click("[data-stream-stop]");
    await page.waitForFunction(()=>/Stopped at sample/.test(document.querySelector("[data-sr-stream-msg]")?.textContent??""));
   } else {
    await page.waitForFunction(()=>Number(document.querySelector("[data-sample-count]")?.dataset.sampleCount)>=4);
    await page.click("[data-sample-stop]");await page.waitForSelector("[data-sampled-operation]",{state:"detached"});
   }
   const {calls,rows}=await page.evaluate(()=>({calls:window.outputChecks,rows:window.__PYDAQ_VIRTUAL_LAB__.getState().artifacts["input.dat"].trim().split("\n").length}));
   assert(calls.some(c=>c[1]==="output_stop")&&!calls.some(c=>c[1]==="run_step_response"));
   let count=0;for(const [at,kind,n] of calls)if(kind==="output_next"){
    count+=n;assert((count-1)*50<=at-calls[0][0]+12,"No future virtual writes");
   }
   const meta=await page.evaluate(()=>JSON.parse(window.__PYDAQ_VIRTUAL_LAB__.getState().artifacts["timing.json"]));
   assert.equal(meta.samples,count);assert.equal(meta.complete,false);
   assert.equal(rows,count);assert(count>=4&&count<39);
   if(mode==="realtime")await page.keyboard.press("Escape");
  }
  for (const family of ["arduino","nidaq"]) for (const mode of ["end","realtime"]) {
    await checkStepAlignment(page, family, mode);
  }
 }finally{await browser.close();}
})().catch(err=>{console.error(err);process.exitCode=1;});
