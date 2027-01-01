const assert=require("node:assert/strict"),fs=require("node:fs/promises"),JSZip=require("jszip");
const {chromium}=require("playwright");
(async()=>{
 const browser=await chromium.launch({executablePath:process.env.CHROMIUM_PATH,args:["--no-sandbox","--disable-dev-shm-usage"]});
 try{
  const page=await browser.newPage();
  const errors=[];
  page.on("pageerror",error=>errors.push(error.message));
  await page.addInitScript(()=>{
   const send=Worker.prototype.postMessage;window.cycles=[];
   Worker.prototype.postMessage=function(msg,...rest){
    const method=msg?.params?.method;
    if(method&&["lqr_start","run_lqr_control","lqr_next","lqr_stop"].includes(method))
     window.cycles.push([performance.now(),method,msg.params.args.count??0]);
    return send.call(this,msg,...rest);
   };
  });
  await page.goto(process.argv[2]);await page.waitForSelector('[data-runtime-layer="2"]',{timeout:90000});
  for(const [board,mode,plot] of [["arduino","hardware","realtime"],["nidaq","hardware","end"],["arduino","simulation","off"]]){
   await page.selectOption("[data-family-select]",board);
   await page.click('[data-nav-op="lqr"]');await page.click('[data-lqr-mode="'+mode+'"]');
   await page.click("[data-lqr-edit-matrices]");
   if(mode==="hardware"){await page.fill("[data-lqr-m]","1");await page.press("[data-lqr-m]","Tab");}
   await page.click("[data-lqr-apply-matrices]");
   if(mode==="simulation")await page.click("[data-lqr-playback] summary");
   await page.click('[data-plot-mode="'+plot+'"]');await page.fill("[data-lqr-ts]",".05");
   await page.fill("[data-lqr-dur]","4");await page.evaluate(()=>window.cycles=[]);
   await page.click("[data-footer-cta]");await page.waitForFunction(()=>window.cycles.length>0);
   assert.equal((await page.evaluate(()=>window.cycles[0]))[1],"lqr_start");
   if(plot==="realtime"){
    await page.waitForFunction(()=>Number(document.querySelector("[data-lqr-results]")?.dataset.shown)>=5);
    await page.click("[data-stream-stop]");await page.waitForFunction(()=>document.querySelector("[data-lqr-stream-msg]").textContent.startsWith("Stopped"));
    await page.getByRole("button",{name:"More plot options"}).click();
    const [file]=await Promise.all([page.waitForEvent("download"),page.click("[data-lqr-export]")]);
    const archive=await JSZip.loadAsync(await fs.readFile(await file.path()));
    const timing=JSON.parse(await archive.file("timing.json").async("string"));
    assert(timing.samples>=5&&timing.samples<81);assert.equal(timing.complete,false);
    assert.equal(timing.valid,false);
    const time = (await archive.file("time.dat").async("string")).trim().split("\n");
    assert.equal(time[0],"0.0");
    assert.deepEqual(time.map(Number),Array.from({length:timing.samples},(_,index)=>index*.05));
    const states = (await archive.file("states.dat").async("string")).trim().split("\n");
    assert.equal(states.length,timing.samples);
    assert(states.every(line=>/^-?\d+\.\d{6} -?\d+\.\d{6}$/.test(line)),
     "Desktop-facing states must be a native two-column whitespace table");
    await page.keyboard.press("Escape");
   }else{
    await page.waitForFunction(()=>Number(document.querySelector("[data-sample-count]")?.dataset.sampleCount)>=5);
    await page.click("[data-sample-stop]");await page.waitForSelector("[data-sampled-operation]",{state:"detached"});
   }
   const calls=await page.evaluate(()=>window.cycles);
   let count=0;for(const [at,kind,n] of calls)if(kind==="lqr_next"){count+=n;assert((count-1)*50<=at-calls[0][0]+15);}
   assert(calls.some(c=>c[1]==="lqr_stop"));assert(count>=5&&count<81);
  }
  for(const [board,plot] of [["arduino","realtime"],["nidaq","off"]]){
   await page.selectOption("[data-family-select]",board);
   await page.click('[data-nav-op="lqr"]');await page.click('[data-lqr-mode="hardware"]');
   await page.click("[data-lqr-edit-matrices]");
   await page.fill("[data-lqr-m]","1");await page.press("[data-lqr-m]","Tab");
   await page.click("[data-lqr-apply-matrices]");
   await page.click('[data-plot-mode="'+plot+'"]');await page.fill("[data-lqr-ts]",".05");
   await page.fill("[data-lqr-dur]","4");await page.check('[data-save-radio="yes"]');
   await page.click("[data-footer-cta]");
   if(plot==="realtime")await page.waitForFunction(()=>Number(document.querySelector("[data-lqr-results]")?.dataset.shown)>=5);
   else await page.waitForFunction(()=>Number(document.querySelector("[data-sample-count]")?.dataset.sampleCount)>=5);
   const download=page.waitForEvent("download",{timeout:5000});
   // A UI timeout should report the actual failing assertion, not a later page close.
   void download.catch(()=>{});
   // Set the actual virtual board fault, without changing any worker reply.
   await page.evaluate(()=>{
    const fault=document.querySelector("[data-hw-fault]");
    fault.value="disconnected";fault.dispatchEvent(new Event("change",{bubbles:true}));
   });
   if(plot==="realtime"){
    const status=page.locator('[data-lqr-stream-msg][role="alert"]');
    await status.filter({hasText:/LQR control stopped: .*disconnected/}).waitFor({timeout:2500});
    assert.equal(await status.evaluate(el=>getComputedStyle(el).clipPath),"none",
     "The stopped-by-fault message must be visibly available, not only announced by assistive technology");
    assert(await page.locator("[data-stream-stop]").isDisabled());
    await page.getByRole("button",{name:"Save and close",exact:true}).press("Enter");
   }else{
    await page.locator('[data-footer-status][role="alert"]').filter({hasText:/LQR control stopped: .*disconnected/})
     .waitFor({timeout:2500});
   }
   const file=await download;
   const archive=await JSZip.loadAsync(await fs.readFile(await file.path()));
   const timing=JSON.parse(await archive.file("timing.json").async("string"));
   assert(timing.samples>=5&&timing.samples<81);
   assert.equal(timing.complete,false);assert.equal(timing.valid,false);
   assert.match(timing.error,/disconnected/);
   const time=(await archive.file("time.dat").async("string")).trim().split(/\s+/).map(Number);
   assert.deepEqual(time,Array.from({length:timing.samples},(_,index)=>index*.05));
   await page.selectOption("[data-hw-fault]","");
  }
  assert.deepEqual(errors,[]);
 }finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
