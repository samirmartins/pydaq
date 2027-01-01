const assert=require("node:assert/strict");
const {chromium}=require("playwright");
(async()=>{
 const browser=await chromium.launch({executablePath:process.env.CHROMIUM_PATH,args:["--no-sandbox","--disable-dev-shm-usage"]});
 try{
  const page=await browser.newPage();await page.goto(process.argv[2]);
  await page.waitForSelector('[data-runtime-layer="2"]',{timeout:90000});
  for(const [width,height,heights] of [[1280,720,[684,425,565,260,684,680]],[1366,768,[710,425,565,260,690,680]],[1360,800,[710,425,565,260,690,680]],[1920,1080,[710,425,565,260,690,680]]]){
   await page.setViewportSize({width,height});
   for(const family of ["arduino","nidaq"]){
    await page.selectOption("[data-family-select]",family);
    const routes=[["get","[data-open-filter-dialog]",900],["model","[data-open-exc-preview]",760],["model","[data-open-model-settings]",870],
      ["model","[data-open-pareto]",540],["lqr","[data-lqr-edit-matrices]",1110],["get",'[data-tool-btn="benchmark"]',980]];
    for(const [i,[operation,trigger,expectedWidth]] of routes.entries()){
     await page.click('[data-nav-op="'+operation+'"]');
     if(i===3)await page.check("[data-gm-multiobj]");
     await page.click(trigger);const modal=page.locator('[role=dialog]:visible').last();const box=await modal.boundingBox();
     assert.deepEqual([box.width,box.height],[expectedWidth,heights[i]],[family,width,height,trigger].join(" · "));
     const actions=await modal.evaluate(el=>{
       const client=el.getBoundingClientRect();
       return Array.from(el.querySelectorAll(".pydaq-dialog-footer-actions button"),button=>{
         const b=button.getBoundingClientRect();
         return [button.textContent.trim(),Math.round(b.x-client.x),Math.round(b.y-client.bottom),Math.round(b.width),Math.round(b.height)];
       });
     });
     const expectedActions=[
       [["Cancel",724,-43,48,27],["Apply filter",778,-46,104,34]],
       [["Cancel",584,-43,48,27],["Apply",638,-46,104,34]],
       [["Cancel",694,-43,48,27],["Apply",748,-46,104,34]],
       [["Cancel",432,-38,48,27],["Apply",486,-38,43,27]],
       [["Cancel",918,-43,48,27],["Apply matrices",972,-46,120,34]],
       [["Close",528,-46,104,34],["Copy report",638,-46,104,34],["Cancel",748,-46,104,34],["Start",858,-46,104,34]],
     ];
     assert.deepEqual(actions,expectedActions[i],[family,width,height,trigger,"footer action bounds"].join(" · "));
     const clipped=await modal.evaluate(el=>{
       const box=el.getBoundingClientRect();
       return Array.from(el.querySelectorAll(".pydaq-dialog-footer button")).some(button=>{
         const b=button.getBoundingClientRect();return b.height>0&&(b.bottom>box.bottom||b.top<box.top);
       });
     });
     assert.equal(clipped,false,"Footer actions must stay inside their window");
     await page.keyboard.press("Escape");await modal.waitFor({state:"hidden"});
    }
   }
  }
 }finally{await browser.close();}
})().catch(err=>{console.error(err);process.exitCode=1;});
