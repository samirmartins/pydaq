const assert=require("node:assert/strict");
const {chromium}=require("playwright");
(async()=>{
 const browser=await chromium.launch({executablePath:process.env.CHROMIUM_PATH,args:["--no-sandbox","--disable-dev-shm-usage"]});
 try{
  const page=await browser.newPage({viewport:{width:1360,height:800}});
  await page.addInitScript(()=>{
   const send=Worker.prototype.postMessage;window.virtualUploads=0;
   Worker.prototype.postMessage=function(msg,...rest){
    if(msg?.params?.method==="virtual_device_check"&&msg.params.args.upload){
     window.virtualUploads++;
     setTimeout(()=>send.call(this,msg,...rest),280);
     return;
    }
    return send.call(this,msg,...rest);
   };
  });
  await page.goto(process.argv[2]);await page.waitForSelector('[data-runtime-layer="2"]',{timeout:90000});
  await page.selectOption("[data-hw-fault]","missing_firmware");
  await page.click('[data-tool-btn="hardware"]');
  const windowPane=page.locator('[role="dialog"]:has([data-hw-upload])');
  const client=await windowPane.boundingBox();
  for(const [label,bounds] of [["Close",[724,497,41,27]],["Upload firmware",[771,494,131,34]]]){
   const r=await windowPane.getByRole("button",{name:label,exact:true}).boundingBox();
   assert.deepEqual([r.x-client.x,r.y-client.y,r.width,r.height].map(Math.round),bounds);
  }
  await page.click("[data-hw-upload]");await page.waitForFunction(()=>window.virtualUploads===1);
  assert(await windowPane.getByRole("button",{name:"Close",exact:true}).isDisabled());
  await page.keyboard.press("Escape");assert(await windowPane.isVisible());
  await page.getByRole("dialog",{name:"Success",exact:true}).getByRole("button",{name:"OK"}).click();
  assert.equal(await windowPane.locator("[data-hw-upload]").textContent(),"Finished");
  await windowPane.getByRole("button",{name:"Finished",exact:true}).click();
  await windowPane.waitFor({state:"detached"});
  assert.equal(await page.evaluate(()=>window.virtualUploads),1);
 }finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
