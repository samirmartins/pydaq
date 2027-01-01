const assert=require("node:assert/strict");
const {chromium}=require("playwright");
(async()=>{
 const browser=await chromium.launch({executablePath:process.env.CHROMIUM_PATH,args:["--no-sandbox","--disable-dev-shm-usage"]});
 try{
  // Three compact desktop clients, derived from the physical release windows and real DPR.
  for(const [width,height] of [[1024,547],[1088,640],[1093,586]]){
   const context=await browser.newContext({viewport:{width,height},deviceScaleFactor:1.25});
   const page=await context.newPage();
   await page.goto(process.argv[2]);
   const shell=page.locator("[data-pydaq-shell]");
   assert.deepEqual(await shell.evaluate(el=>{
    const b=el.getBoundingClientRect(); return [b.width,b.height,devicePixelRatio];
   }),[width,height,1.25],"A compact desktop stays inside its client at 125%; it is not a taller mobile document");
   const raster=await shell.screenshot();
   assert.deepEqual([raster.readUInt32BE(16),raster.readUInt32BE(20)],[Math.round(width*1.25),Math.round(height*1.25)]);
   const audit=await shell.evaluate(el=>({
    rail:getComputedStyle(el.querySelector(".pydaq-rail")).flexDirection,
    formScroll:getComputedStyle(el.querySelector("[data-form-pane]")).overflowY,
   }));
   assert.deepEqual(audit,{rail:"column",formScroll:"auto"});
   for(const family of ["arduino","nidaq"]){
    await page.selectOption("[data-family-select]",family);
    for(const op of ["get","send","step","model","pid","lqr","ddc"]){
     await page.locator('[data-nav-op="'+op+'"]').click();
     const view=await shell.evaluate(el=>{
      const b=el.getBoundingClientRect(),footer=el.querySelector("[data-footer-cta]").getBoundingClientRect();
      const head=el.querySelector("[data-help-btn]").getBoundingClientRect();
      return [el.querySelector("h2").textContent,footer.right<=b.right&&footer.bottom<=b.bottom,head.right<=b.right];
     });
     assert(view[0] && view[1] && view[2],`${width}×${height} ${family}/${op} has a reachable primary action and Help`);
     assert(!(await page.getByLabel("Session summary",{exact:true}).isVisible()),
       "The native compact mode hides the card without changing operation state");
    }
   }
   await context.close();
  }
 }finally{await browser.close();}
})().catch(err=>{console.error(err);process.exitCode=1;});
