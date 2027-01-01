const {chromium}=require("playwright"),assert=require("node:assert/strict");
(async()=>{
 const browser=await chromium.launch({executablePath:process.env.CHROMIUM_PATH,args:["--no-sandbox","--disable-dev-shm-usage"]});
 try{
  const page=await browser.newPage({viewport:{width:1360,height:800}});
  await page.goto(process.argv[2]);await page.waitForSelector('[data-runtime-layer="2"]',{timeout:60000});
  await page.setViewportSize({width:1920,height:1080});
  const shell=page.locator(".pydaq-shell");
  const size=async()=>{const {width,height}=await shell.boundingBox();return [width,height];};
  assert.deepEqual(await size(),[1360,800],"The launched desktop window retains its normal size on a large display");
  await page.getByRole("button",{name:"Maximize workbench"}).click();
  assert.deepEqual(await size(),[1920,1080]);
  await page.getByRole("button",{name:"Restore workbench size"}).click();assert.deepEqual(await size(),[1360,800]);
  await page.setViewportSize({width:1360,height:800});await page.evaluate(()=>window.scrollTo(0,0));
  // Text ink tops, measured on the seven release windows at 1360 x 800, normal scale.
  const groups={get:{"Analog inputs":105,"Sampling":229,"Output":396},send:{"Signal routing":105,"Sampling":229,"Signal file":355},
    step:{"Signal routing":105,"Sampling":305,"Output":606},model:{"Signal routing":105,"Sampling":349,"Output":594},
    pid:{"Operating mode":106,"Reference and timing":283,"Controller gains":439},
    lqr:{"Operating mode":106,"System and reference":255,"Plot and recording":500},ddc:{"Session":106,"Recording":381}};
  const differences={};
  for(const [selector,expected] of [['[data-nav-op=get]',[14,127,214,36]],['[data-nav-op=model]',[14,253,214,36]],['[data-nav-op=pid]',[14,330,214,36]]]){
    const r=await page.locator(selector).boundingBox(),values=[r.x,r.y,r.width,r.height];
    values.forEach((v,i)=>assert(Math.abs(v-expected[i])<=3,`${selector}: ${values} vs desktop ${expected}`));
  }
  for(const [op,targets] of Object.entries(groups)){
   await page.click('[data-nav-op="'+op+'"]');
   if(["pid","lqr","ddc"].includes(op))await page.click('[data-'+op+'-mode="simulation"]');
   if(op==="send")await page.selectOption("[data-sd-preset]","file");
   const save=page.locator('[data-save-radio=yes]');if(await save.count())await save.check();
   if(["get","send","step","model"].includes(op))await page.click('[data-plot-mode=end]');
   await page.locator("[data-form-pane]").evaluate(e=>e.scrollTop=0);
   const geometry=await page.locator("[data-form-pane] h3").evaluateAll(els=>Object.fromEntries(els.map(e=>{
      const box=e.getBoundingClientRect(),style=getComputedStyle(e);
      const ctx=document.createElement("canvas").getContext("2d");ctx.font=style.font;
      const number=name=>parseFloat(style[name])||0;
      const inset=number("paddingTop")+number("borderTopWidth");
      const content=box.height-inset-number("paddingBottom")-number("borderBottomWidth");
      const ink=ctx.measureText(e.innerText),line=parseFloat(style.lineHeight)||content;
      const inkTop=box.top+inset+(line-ink.fontBoundingBoxAscent-ink.fontBoundingBoxDescent)/2+ink.fontBoundingBoxAscent-ink.actualBoundingBoxAscent;
      return [e.innerText,Math.round(inkTop)];
   })));
   if(op==="get"){
     for(const [selector,expected] of [['[data-plot-mode=realtime]',[636,113]],['[data-save-path]',[267,646]]]){
       const r=await page.locator(selector).boundingBox(),values=[r.x,r.width];
       values.forEach((v,i)=>assert(Math.abs(v-expected[i])<=4,`${selector}: ${values} vs desktop ${expected}`));
     }
   }
   if(op==="model"){
     await page.fill('[data-gm-dur]','10');
     const summary=await page.locator('.pydaq-summary-pane').innerText();
     assert.match(summary,/Automatic PRBS\s+Up to 10 s for the step and 10 s for PRBS/);
     assert.match(summary,/Validation\s+30% chronological split \(1 PRBS period\)/);
     assert(!summary.includes("Planned samples"),"Do not report a sample count before measuring the automatic design");
   }
   if(op==="step"){
     await page.fill("[data-sr-dur]","4");await page.fill("[data-sr-steptime]","3.8");
     const preview=page.locator("[data-step-preview-box]");
     const points=await preview.locator("polyline").getAttribute("points");
     assert.deepEqual(points.trim().split(/\s+/).map(s=>s.split(",").map(Number)),[[14,72],[253,72],[253,36],[266,36]],"95% step must be drawn at 95%, never clamped to 85%");
     await page.fill("[data-sr-steptime]","4");assert.match(await preview.innerText(),/outside session duration/);
   }
   differences[op]=Object.fromEntries(Object.entries(targets).map(([k,n])=>[k,geometry[k]-n]));
  }
  assert(Object.values(differences).every(g=>Object.values(g).every(v=>Math.abs(v)<=9)),JSON.stringify(differences));
 }finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
