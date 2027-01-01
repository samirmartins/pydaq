const assert=require("node:assert/strict");
const {chromium}=require("playwright");
(async()=>{
  const b=await chromium.launch({executablePath:process.env.CHROMIUM_PATH,args:["--no-sandbox"]});
  try{
    const page=await b.newPage({viewport:{width:1360,height:800}});
    await page.goto(process.argv[2]);await page.waitForSelector('[data-runtime-layer="2"]',{timeout:60000});
    for(const [op,expected,n] of [["get",["Original Data - (A0)"],61],["send",["Sent Data - (D2)"],60],["step",["Output - (A0)","Input - (D2)"],80]]){
      await page.click('[data-nav-op="'+op+'"]');
      if(op==="send")await page.setInputFiles("[data-sd-file]",{name:"square.dat",mimeType:"text/plain",buffer:Buffer.from(Array.from({length:n},(_,i)=>Math.floor(i/8)%2?"5":"0").join("\n"))});
      if(op==="get")await page.fill("[data-gd-dur]","3");
      if(op==="step"){await page.fill("[data-sr-steptime]","1");await page.fill("[data-sr-dur]","4");}
      await page.click('[data-plot-mode="end"]');await page.click("[data-footer-cta]");
      const win=page.getByRole("dialog").last();await win.locator("canvas").first().waitFor();
      const receipt=page.getByRole("status",{name:"Session complete"});
      await receipt.waitFor({timeout:3000});
      assert.match(await receipt.innerText(),new RegExp(n+"(?:/"+n+")? (?:paired )?samples"));
      assert.equal(await receipt.getAttribute("aria-modal"),null);
      assert(!await receipt.evaluate(node=>node.contains(document.activeElement)));
      await receipt.getByRole("button",{name:"OK"}).click();
      assert(!(await receipt.isVisible()));
      assert(await win.isVisible());
      assert.deepEqual(await win.locator(".legend-toggle").allTextContents(),expected);
      const pane=await win.locator(".u-wrap").first().boundingBox();
      assert(pane.height>=365,"Final plot must not leave half its window unused: "+JSON.stringify(pane));
      await win.locator('[data-win-span="10"]').click();assert.equal(await win.locator('[data-win-span="10"]').getAttribute("aria-pressed"),"true");
      await win.locator("[data-plot-reset]").click();await win.locator("[data-plot-crosshair-btn]").click();
      assert.equal(await win.locator("[data-plot-crosshair-btn]").getAttribute("aria-pressed"),"true");
      assert.match(await win.locator("[data-plot-statusbar]").innerText(),new RegExp("Samples "+n+"\\b"));
      if(op!=="get")assert(await win.locator('[aria-label="PWM (0–255)"]').count()===1,"Arduino plots include the right PWM axis even for D2");
      const png=await Promise.all([page.waitForEvent("download"),win.locator("[data-plot-png]").click()]);
      assert.match(png[0].suggestedFilename(),/\.png$/);
      await page.keyboard.press("Escape");
    }
  }finally{await b.close();}
})().catch(e=>{console.error(e);process.exitCode=1});
