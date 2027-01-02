const assert=require("node:assert/strict");
const {chromium}=require("playwright");

// Compare the actual canvas paths with noise off. On the first RC stage the
// rising output segment must start at the vertical input edge, to the pixel.
async function checkFirstEdge(page, selector, input = "#005452", output = "#973909") {
  const canvas = page.locator(selector);
  await page.waitForFunction(({selector, input, output}) => {
    const edges = document.querySelector(selector)?.edges;
    return edges?.[input] && edges?.[output];
  }, {selector, input, output}, {timeout:10000});
  const edges = await canvas.evaluate(node => node.edges);
  assert.equal(edges[input], edges[output], selector+": "+JSON.stringify(edges));
}

(async()=>{
 const browser=await chromium.launch({executablePath:process.env.CHROMIUM_PATH,args:["--no-sandbox","--disable-dev-shm-usage"]});
 try{
  const page=await browser.newPage();
  await page.addInitScript(()=>{
   const line = Path2D.prototype.lineTo, stroke = CanvasRenderingContext2D.prototype.stroke;
   Path2D.prototype.lineTo = function(x, y) {
     if (this.lastY !== undefined && this.lastY !== y) this.edge ??= this.lastX;
     this.lastX = x; this.lastY = y;
     return line.call(this, x, y);
   };
   CanvasRenderingContext2D.prototype.stroke = function(...args) {
     if (args[0]?.edge !== undefined) (this.canvas.edges ??= {})[this.strokeStyle] = args[0].edge;
     return stroke.apply(this, args);
   };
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
   await page.fill("#bench-noise","0");
   await page.click('[data-nav-op="model"]');
   if (board === "arduino") {
    await page.click("[data-open-exc-preview]");
    await page.check("[data-prbs-auto]");
    await page.click("[data-sig-autodesign]");
    await checkFirstEdge(page,".prbs-probe-body canvas");
    await page.click("[data-probe-continue]");
    await page.waitForSelector("[data-timing-keep], [data-prbs-fit] canvas");
    if (await page.isVisible("[data-timing-keep]")) await page.click("[data-timing-keep]");
    await checkFirstEdge(page,"[data-prbs-fit] canvas","#214788","#005452");
    const fit = page.locator("[data-prbs-fit]");
    await fit.locator("[data-plot-crosshair-btn]").click();
    const box = await fit.locator(".u-over").boundingBox();
    await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2);
    await fit.locator("[data-plot-crosshair]:not(:empty)").waitFor({state:"attached"});
    assert.match(await fit.locator("[data-plot-crosshair]").innerText(), /Input .*Measured /);
    await page.keyboard.press("Escape");
   }
   await page.check("[data-gm-multiobj]");
   await page.fill("[data-gm-ts]",".05");
   await page.click("[data-open-pareto]");await page.selectOption("[data-pareto-source]","sweep");
   await page.click("[data-setup-apply]");await page.evaluate(()=>{window.sweep=[];window.calibration=[];});
   await page.click("[data-open-static-sweep]");
   await page.waitForFunction(()=>window.sweep.length>2);
   await checkFirstEdge(page,"[data-sweep-history] canvas");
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
