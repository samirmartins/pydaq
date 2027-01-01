const assert=require("node:assert/strict");
const {chromium}=require("playwright");
(async()=>{
 const browser=await chromium.launch({executablePath:process.env.CHROMIUM_PATH,args:["--no-sandbox","--disable-dev-shm-usage"]});
 try {
  const page=await browser.newPage();
  await page.addInitScript(()=>{
   const send=Worker.prototype.postMessage;
   Worker.prototype.postMessage=function(msg,...args){
    const method=msg?.params?.method;
    if(method&&["run_send_data","output_start","output_next","output_stop"].includes(method)){
     window.outputChecks.push([performance.now(),method,msg.params.args.count??0]);
    }
    return send.call(this,msg,...args);
   };
   window.outputChecks=[];
  });
  await page.goto(process.argv[2]);await page.waitForSelector('[data-runtime-layer="2"]',{timeout:90000});
  for(const family of ["arduino","nidaq"])for(const mode of ["off","end","realtime"]){
   await page.selectOption("[data-family-select]",family);await page.click('[data-nav-op="send"]');
   await page.selectOption("[data-sd-preset]","prbs");
   if(family==="arduino"){
    await page.click("[data-sd-ch-summary]");for(const ch of await page.locator("[data-sd-channel]").all())await ch.setChecked((await ch.inputValue()).startsWith("D9 "));
    await page.keyboard.press("Escape");
   }
   await page.click('[data-plot-mode="'+mode+'"]');await page.fill("[data-sd-ts]",".05");
   await page.fill("[data-sd-duration]","2");
   await page.evaluate(()=>window.outputChecks=[]);
   await page.click("[data-footer-cta]");
   await page.waitForFunction(()=>window.outputChecks.length>0);
   assert.equal((await page.evaluate(()=>window.outputChecks[0]))[1],"output_start","Do not run all writes before elapsed time");
   if(mode==="realtime"){
    await page.waitForFunction(()=>/Sending sample (?:[4-9]|[1-9]\d+)/.test(document.querySelector("[data-sd-stream-msg]")?.textContent??""));
    await page.click("[data-stream-stop]");
    await page.waitForFunction(()=>/Stopped at sample/.test(document.querySelector("[data-sd-stream-msg]")?.textContent??""));
   } else {
    await page.waitForFunction(()=>Number(document.querySelector("[data-sample-count]")?.dataset.sampleCount)>=4);
    await page.click("[data-sample-stop]");await page.waitForSelector("[data-sampled-operation]",{state:"detached"});
   }
   const {calls,rows}=await page.evaluate(()=>({calls:window.outputChecks,rows:window.__PYDAQ_VIRTUAL_LAB__.getState().artifacts["input.dat"].trim().split("\n").length}));
   assert(calls.some(c=>c[1]==="output_stop")&&!calls.some(c=>c[1]==="run_send_data"));
   let count=0;for(const [at,kind,n] of calls)if(kind==="output_next"){
    count+=n;assert((count-1)*50<=at-calls[0][0]+12,"No future virtual writes");
   }
   assert.equal(rows,count);assert(count>=4&&count<39);
   if(mode==="realtime")await page.keyboard.press("Escape");
  }
 }finally{await browser.close();}
})().catch(err=>{console.error(err);process.exitCode=1;});
