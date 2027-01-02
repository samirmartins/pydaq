const assert=require("node:assert/strict");
const {chromium}=require("playwright");
(async()=>{
 const browser=await chromium.launch({executablePath:process.env.CHROMIUM_PATH,args:["--no-sandbox","--disable-dev-shm-usage"]});
 try{
  const page=await browser.newPage();
  await page.addInitScript(()=>{
   const send=Worker.prototype.postMessage;window.sweep=[];window.calibration=[];
   Worker.prototype.postMessage=function(msg,...rest){
    const method=msg?.params?.method;
    if(method==="prbs_probe_start"||method==="prbs_probe_next"){
     const watch=({data})=>{
      if(data.id!==msg.id)return;
      this.removeEventListener("message",watch);
      const result=data.result?.result;
      if(result)window.calibration.push({method,at:performance.now(),args:msg.params.args,header:result.stage==="clock",samples:result.time?.length,plan:result.plan});
     };this.addEventListener("message",watch);
    }
    if(method==="static_start"||method==="static_next"){
     const listener=({data})=>{
      if(data.id!==msg.id)return;
      this.removeEventListener("message",listener);
      const result=data.result?.result;
      if(result)window.sweep.push({method,at:performance.now(),trace:result.trace.time,first:result.first,period:result.period});
     };
     this.addEventListener("message",listener);
    }
    return send.call(this,msg,...rest);
   };
  });
  await page.goto(process.argv[2]);await page.waitForSelector('[data-runtime-layer="2"]',{timeout:90000});
  for(const board of ["arduino","nidaq"]){
   await page.selectOption("[data-family-select]",board);
   await page.click('[data-nav-op="model"]');await page.check("[data-gm-multiobj]");
   await page.fill("[data-gm-ts]",".05");
   await page.click("[data-open-pareto]");await page.selectOption("[data-pareto-source]","sweep");
   await page.click("[data-setup-apply]");await page.evaluate(()=>{window.sweep=[];window.calibration=[];});
   await page.click("[data-open-static-sweep]");
   await page.waitForFunction(()=>window.sweep.length>2);
   const {frames,calibration}=await page.evaluate(()=>({frames:window.sweep,calibration:window.calibration}));
   assert(calibration.length>=3,"The automatic sweep must measure settling, not precalculate it");
   assert.equal(calibration[0].args.calibration_only,true);
   assert(calibration[0].header);assert.equal(calibration[0].samples,0);
   assert(calibration.at(-1).plan.settling_s>0&&frames[0].at>=calibration.at(-1).at);
   assert.equal(frames[0].method,"static_start");
   assert.equal(frames[0].trace.length,0,"Static planning must not precompute measured points");
   for(const frame of frames.slice(1)){
    assert(frame.trace.length>0 && frame.trace.at(-1)*1000<=frame.at-frames[0].at+15,"Only elapsed scans may reach the worker");
   }
   await page.click("[data-sweep-stop]");await page.waitForSelector("[data-sweep-modal]",{state:"detached"});
   assert.equal(await page.evaluate(()=>window.__PYDAQ_VIRTUAL_LAB__.getState().lastStaticSweep),null);
  }
 }finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
