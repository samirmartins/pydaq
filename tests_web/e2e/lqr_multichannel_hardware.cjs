const assert=require("node:assert/strict"),fs=require("node:fs/promises"),JSZip=require("jszip");
const {chromium}=require("playwright");

(async()=>{
 const browser=await chromium.launch({executablePath:process.env.CHROMIUM_PATH,args:["--no-sandbox","--disable-dev-shm-usage"]});
 try{
  const page=await browser.newPage({viewport:{width:1360,height:800}});
  await page.goto(process.argv[2]);await page.waitForSelector('[data-runtime-layer="2"]',{timeout:45000});
  for(const [family,inputs,outputs] of [
   ["arduino",["A0","A1"],["D3","D5"]],
   ["nidaq",["Dev1/ai0","Dev1/ai1"],["Dev1/ao0","Dev1/ao1"]],
  ]){
   await page.selectOption("[data-family-select]",family);
   await page.click('[data-nav-op="lqr"]');
   await page.click('[data-lqr-mode="hardware"]');
   const pick=async (name,wanted)=>{
    const trigger=page.locator("[data-lqr-"+name+"] summary");
    assert.equal(await trigger.count(),1,"Hardware uses a checkable channel menu rather than a single-select list");
    await trigger.press("Enter");
    const available=await page.locator("[data-lqr-"+name+"] input[type=checkbox]").all();
    for(const option of available)if(wanted.includes(await option.inputValue()))await option.check();
    for(const option of available)if(!wanted.includes(await option.inputValue()))await option.uncheck();
    await page.keyboard.press("Escape");
    return trigger;
   };
   const ai=await pick("in",inputs),ao=await pick("out",outputs);
   assert.equal((await ai.innerText()).trim(),inputs.join(", "));
   assert.equal((await ao.innerText()).trim(),outputs.join(", "));
   if(family==="nidaq"){
    await page.selectOption("[data-control-terminal]","RSE");
    await ai.press("Enter");
    assert(await page.locator('[data-lqr-in] input[value="Dev1/ai7"]').isVisible());
    await page.keyboard.press("Escape");
    await page.selectOption("[data-control-terminal]","Diff");
    assert.equal(await page.locator('[data-lqr-in] input[value="Dev1/ai7"]').count(),0);
    assert.equal((await ai.innerText()).trim(),inputs.join(", "));
   }
   await page.click("[data-lqr-edit-matrices]");
   const set=async(sel,v)=>{await page.fill(sel,v);await page.press(sel,"Tab");};
   await set("[data-lqr-n]","2");await set("[data-lqr-m]","2");
   assert.equal(await page.locator('[data-mat="A"]').count(),4);
   assert.equal(await page.locator('[data-mat="B"]').count(),4);
   await page.click("[data-lqr-apply-matrices]");
   await page.click('[data-plot-mode="off"]');
   await page.fill("[data-lqr-ts]",".05");await page.fill("[data-lqr-dur]","1");
   await page.check('[data-save-radio="yes"]');
   const cta=page.locator("[data-footer-cta]");
   assert(await cta.isEnabled());
   const downloading=page.waitForEvent("download",{timeout:10000});
   void downloading.catch(()=>{});
   await cta.press("Enter");
   const archive=await JSZip.loadAsync(await fs.readFile(await (await downloading).path()));
   const timing=JSON.parse(await archive.file("timing.json").async("string"));
   assert.deepEqual(timing.input_channels,inputs);assert.deepEqual(timing.output_channels,outputs);
   assert.equal(timing.plant_actuator_output,outputs[0]);
   assert.equal(timing.samples,21);assert(timing.valid&&timing.complete);
   for(const name of ["states","error","control","output"]){
    const lines=(await archive.file(name+".dat").async("string")).trim().split(/\r?\n/);
    assert.equal(lines.length,21);
    assert(lines.every(line=>line.trim().split(/\s+/).length===2));
   }
   await page.click('[data-lqr-mode="simulation"]');
   assert(!(await ai.isVisible()));assert(!(await ao.isVisible()));
   assert(await cta.isEnabled(),"Simulation uses the two configured mathematical inputs without a physical picker");
   await page.click('[data-lqr-mode="hardware"]');
   assert.equal((await ai.innerText()).trim(),inputs.join(", "));
  }
 }finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
