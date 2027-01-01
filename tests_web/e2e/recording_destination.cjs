const {chromium}=require("playwright"),assert=require("node:assert/strict");
(async()=>{
 const browser=await chromium.launch({executablePath:process.env.CHROMIUM_PATH,args:["--no-sandbox","--disable-dev-shm-usage"]});
 try{
  const page=await browser.newPage();
  await page.goto(process.argv[2]);await page.waitForSelector('[data-runtime-layer="2"]',{timeout:60000});
  await page.check('[data-save-radio="yes"]');
  await page.evaluate(()=>{
    window.writes=[];window.mode="cancel";
    window.showDirectoryPicker=async opts=>{
      if(window.mode==="cancel")throw new DOMException("Dismissed","AbortError");
      if(opts.mode!=="readwrite")throw Error("Missing write permission request");
      return {name:"Selected session folder",getFileHandle:async(name,flags)=>{
        if(!flags?.create){
          if(window.mode==="existing")return {};
          throw new DOMException("Not found","NotFoundError");
        }
        return {createWritable:async()=>{
          let signature;
          return {write:async blob=>{signature=[...new Uint8Array(await blob.slice(0,4).arrayBuffer())];},close:async()=>{
            if(window.mode==="close-fails")throw new DOMException("Unable to commit the selected folder","NoModificationAllowedError");
            window.writes.push({name,signature});
          }};
        }};
      }};
    };
  });
  await page.fill("[data-save-path]","requested-not-granted");
  assert.match(await page.innerText("[data-summary-list]"),/Browser downloads/i,"A typed path does not grant the browser a destination");
  const before=await page.inputValue("[data-save-path]");await page.click("[data-browse-path]");
  assert.equal(await page.inputValue("[data-save-path]"),before,"Cancel must not replace a recording destination");
  await page.evaluate(()=>window.mode="accept");await page.click("[data-browse-path]");
  await page.waitForFunction(()=>document.querySelector("[data-save-path]").value==="Selected session folder",null,{timeout:2500});
  await page.click('[data-plot-mode="end"]');await page.fill("[data-gd-dur]",".5");await page.click("[data-footer-cta]");
  await page.getByRole("button",{name:"More plot options"}).click();
  await page.waitForSelector("[data-recording-save]:enabled");
  const receipt=page.getByRole("status",{name:"Session complete",exact:true});
  await page.waitForFunction(()=>window.writes.length===1,null,{timeout:3000});
  await receipt.getByRole("button",{name:"OK"}).click();
  assert.equal(await receipt.count(),0);
  const zip=page.getByRole("button",{name:"Export ZIP",exact:true});await zip.click();await zip.click();
  await page.waitForFunction(()=>window.writes.length===3,null,{timeout:5000});
  const records=await page.evaluate(()=>window.writes);assert.equal(new Set(records.map(r=>r.name)).size,records.length);
  assert(records.every(r=>r.name.endsWith(".zip")&&r.signature.join()==="80,75,3,4"));
  await page.evaluate(()=>window.mode="existing");
  const fallback=page.waitForEvent("download");await zip.click();
  assert.match((await fallback).suggestedFilename(), /^data_acquisition_\d{4}-\d{2}-\d{2}_\d{2}-\d{2}-\d{2}\.zip$/);
  assert.equal(await page.evaluate(()=>window.writes.length),records.length,"Never replace an existing recording");
  await page.keyboard.press("Escape");
  await page.evaluate(()=>window.mode="accept"); await page.click("[data-browse-path]");
  await page.waitForFunction(()=>document.querySelector("[data-summary-list]").textContent.includes("Selected session folder"));
  await page.evaluate(()=>window.mode="close-fails");
  await page.click('[data-plot-mode="off"]');
  const failedSave=page.waitForEvent("download");
  await page.click("[data-footer-cta]");
  assert.match((await failedSave).suggestedFilename(), /^data_acquisition_\d{4}-\d{2}-\d{2}_\d{2}-\d{2}-\d{2}\.zip$/);
  const warning=page.getByRole("status",{name:"Session complete with save errors"});
  await warning.waitFor({timeout:4000});
  assert.equal(await warning.getAttribute("data-notice-tone"),"warning");
  assert.match(await warning.innerText(),/Could not write the selected folder.*ZIP download was requested/s);
  assert.equal(await receipt.count(),0,"A failed write must not also announce an unqualified successful receipt");
  assert.equal(await page.evaluate(()=>window.writes.length),records.length);
  await warning.getByRole("button",{name:"OK"}).press("Enter");
  await page.fill("[data-save-path]","edited-label");
  await page.evaluate(()=>{window.showDirectoryPicker=undefined;});await page.click("[data-browse-path]");
  assert.equal(await page.inputValue("[data-save-path]"),"edited-label");
  assert.match(await page.innerText("[data-footer-status]"),/browser downloads/i);
 }finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
