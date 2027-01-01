const assert=require("node:assert/strict"),fs=require("node:fs/promises"),JSZip=require("jszip");
const {chromium}=require("playwright");
(async()=>{
 const browser=await chromium.launch({executablePath:process.env.CHROMIUM_PATH,args:["--no-sandbox","--disable-dev-shm-usage"]});
 try {
  const page=await browser.newPage();let downloaded=[];
  page.on("download",file=>downloaded.push(file.suggestedFilename()));
  await page.goto(process.argv[2]);await page.waitForSelector('[data-runtime-layer="2"]',{timeout:90000});
  for(const [family,save] of [["arduino",true],["nidaq",true],["nidaq",false]]){
   await page.selectOption("[data-family-select]",family);
   await page.click('[data-nav-op="send"]');
   assert.deepEqual(await page.locator("[data-sd-preset] option").evaluateAll(items=>items.map(o=>o.value)),
    ["file","prbs","aprbs","multisine","chirp","band_limited_noise","ternary","double_pulse","sine","square"],
    "Signal Generation offers exactly the ten released source choices, without web-only Step/Ramp presets");
   await page.selectOption("[data-sd-preset]","prbs");
   await page.click('[data-plot-mode="off"]');
   await page.check("[data-sd-savetime]");
   if(!save)await page.uncheck("[data-sd-savetime]");
   await page.fill("[data-sd-ts]",".05");await page.fill("[data-sd-duration]","1");
   const next=save?page.waitForEvent("download",{timeout:4000}):null;
   await page.click("[data-footer-cta]");
   if(next){
    const file=await next;assert.match(file.suggestedFilename(), /^signal_generation_\d{4}-\d{2}-\d{2}_\d{2}-\d{2}-\d{2}\.zip$/);
    const zip=await JSZip.loadAsync(await fs.readFile(await file.path()));
    assert.deepEqual(Object.keys(zip.files).sort(),["time.dat","timing.json"]);
    const timing=JSON.parse(await zip.file("timing.json").async("string"));
    const times=(await zip.file("time.dat").async("string")).trim().split("\n").map(Number);
    assert.equal(times.length,timing.samples);assert.equal(timing.requested_s,.05);
    assert(timing.valid&&timing.complete);assert.equal(timing.board,family==="arduino"?"Arduino":"NI-DAQ");
    for(let k=0;k<times.length;k++)assert(Math.abs(times[k]-k*.05)<1e-10);
   }
   await page.locator("[data-sd-complete]").waitFor();
  }
  assert.equal(downloaded.length,2);
  for(const name of downloaded) assert.match(name,/^signal_generation_\d{4}-\d{2}-\d{2}_\d{2}-\d{2}-\d{2}\.zip$/);
  for(const [family,device,low,span,levels,code] of [
    ["arduino","Arduino Uno (COM1)",0,5,255,130],
    ["nidaq","USB-6008 (Dev1)",0,5,4095,2050],
    ["nidaq","USB-6211 (Dev2)",-10,20,65535,41000],
  ]){
    await page.selectOption("[data-family-select]",family);
    await page.selectOption("[data-device-select]",{label:device});
    await page.click('[data-nav-op="send"]');
    if(family==="arduino"){
      await page.click("[data-sd-ch-summary]");
      await page.check('[data-sd-channel][value^="D3"]');
      await page.uncheck('[data-sd-channel][value="D2"]');
      await page.click("[data-sd-ch-summary]");
    }
    await page.selectOption("[data-sd-preset]","file");
    await page.click('[data-plot-mode="realtime"]');
    const values=[0,1,2,3].map(i=>low+(code+i)*span/levels);
    const picker=page.waitForEvent("filechooser");
    await page.getByRole("button",{name:"Browse",exact:true}).click();
    await (await picker).setFiles({name:"codes.dat",mimeType:"text/plain",buffer:Buffer.from(values.join("\n"))});
    await page.click("[data-footer-cta]");
    await page.waitForFunction(()=>document.querySelector("[data-sd-stream-msg]")?.textContent.includes("complete"),null,{timeout:5000});
    const plot=page.locator("[data-sd-result]");
    const png=page.waitForEvent("download");
    await plot.locator("[data-plot-png]").click();
    assert.equal((await png).suggestedFilename(),"plot.png");
    await plot.locator("[data-plot-crosshair-btn]").click();
    const area=await plot.locator(".u-over").boundingBox();
    for(const [i,v] of values.entries()){
      await page.mouse.move(area.x+2+(area.width-4)*i/3,area.y+area.height/2);
      const text=await plot.locator("[data-plot-crosshair]").innerText();
      assert(Math.abs(Number(text.split(" ").at(-1))-v)<span/levels/100,device+" "+text+" expected "+v);
    }
    await page.keyboard.press("Escape");
  }
 }finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
