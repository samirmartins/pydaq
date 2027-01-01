const assert=require("node:assert/strict");
const {chromium}=require("playwright");
(async()=>{
 const browser=await chromium.launch({executablePath:process.env.CHROMIUM_PATH,args:["--no-sandbox","--disable-dev-shm-usage"]});
 try{
  const page=await browser.newPage({viewport:{width:1360,height:800}});
  await page.goto(process.argv[2]); await page.waitForSelector('[data-runtime-layer="2"]',{timeout:90000});
  const card=page.getByLabel("Session summary",{exact:true});
  const area=card.locator("[data-summary-scroll]");
  const button=card.locator("[data-summary-hw-btn]");
  const bounds=async locator=> {
   const outer=await page.locator("[data-pydaq-shell]").boundingBox();
   const b=await locator.boundingBox();
   assert(b,"The native workbench item is visible");
   return [b.x-outer.x,b.y-outer.y,b.width,b.height].map(Math.round);
  };
  for(const family of ["arduino","nidaq"]){
   await page.selectOption("[data-family-select]",family);
   for(const op of ["get","send","step","model","pid","lqr","ddc"]){
    await page.click('[data-nav-op="'+op+'"]');
    const title=card.getByRole("heading",{name:"SESSION SUMMARY",exact:true});
    assert.deepEqual(await title.evaluate(el=>{
     const css=getComputedStyle(el);
     return [css.fontSize,css.lineHeight,css.letterSpacing,css.color,css.fontWeight];
    }),["14px","20px","normal","rgb(0, 84, 82)","700"],`${family}/${op}: released summary title`);
    assert.deepEqual(await bounds(area),[1044,98,274,family==="arduino"?553:552],`${family}/${op}: scroll area`);
    assert.deepEqual(await bounds(button),[1044,family==="arduino"?657:656,274,family==="arduino"?36:37],
      `${family}/${op}: hardware action below the scrolling summary`);
   }
  }
  await page.selectOption("[data-family-select]","arduino");
  await page.click('[data-nav-op="get"]');
  await page.fill("[data-save-path]","requested-folder-"+"long-label-".repeat(100));
  assert(await area.evaluate(el=>el.scrollHeight>el.clientHeight),"A long real configuration scrolls inside the card");
  assert(await card.evaluate(el=>el.scrollHeight<=el.clientHeight),"The hardware action is not inside the scrolling text");
  await area.press("End");
  await page.waitForFunction(()=>document.querySelector("[data-summary-scroll]").scrollTop>0);
  assert.deepEqual(await bounds(button),[1044,657,274,36]);
  await button.click();
  await page.getByRole("dialog",{name:"PyDAQ - Firmware Manager",exact:true}).waitFor();
 }finally{await browser.close();}
})().catch(err=>{console.error(err);process.exitCode=1;});
