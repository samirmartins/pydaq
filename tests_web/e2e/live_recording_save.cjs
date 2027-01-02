const assert=require("node:assert/strict");
const fs=require("node:fs/promises"),JSZip=require("jszip");
const {chromium}=require("playwright");
(async()=>{
 const browser=await chromium.launch({executablePath:process.env.CHROMIUM_PATH,args:["--no-sandbox","--disable-dev-shm-usage"]});
 try {
  for(const [family,save] of [["arduino",true],["nidaq",true],["arduino",false]]){
   const page=await browser.newPage();let downloads=0;
   page.on("download",()=>downloads++);
   await page.goto(process.argv[2]);await page.waitForSelector('[data-runtime-layer="2"]',{timeout:90000});
   await page.selectOption("[data-family-select]",family);
   await page.click('[data-nav-op="model"]');
   await page.selectOption("[data-gm-mode]","live");
   await page.click("[data-open-exc-preview]");await page.uncheck("[data-prbs-auto]");await page.click("[data-prbs-apply]");
   await page.fill("[data-gm-ts]",".05");await page.fill("[data-gm-start]",".5");
   await page.check('[data-save-radio="'+(save?"yes":"no")+'"]');
   await page.click("[data-footer-cta]");
   await page.waitForFunction(()=>/^(?:[6-9]|[1-9]\d+) samples/.test(document.querySelector("[data-live-stream-msg]")?.textContent??""));
   assert.match(await page.innerText("[data-live-fit-summary]"),/Waiting for a model/);
   const download=save?page.waitForEvent("download",{timeout:3500}):null;
   await page.click("[data-live-stop]");
   if(download){
    const file=await download;assert.match(file.suggestedFilename(), /^system_identification_\d{4}-\d{2}-\d{2}_\d{2}-\d{2}-\d{2}\.zip$/);
    const archive=await JSZip.loadAsync(await fs.readFile(await file.path()));
    assert.deepEqual(Object.keys(archive.files).sort(),["input.dat","output.dat","time.dat","timing.json"]);
    const timing=JSON.parse(await archive.file("timing.json").async("string"));
    const times=(await archive.file("time.dat").async("string")).trim().split("\n").map(Number);
    assert.equal(timing.samples,times.length);
    assert.equal(times[0],family==="arduino"?.05:0);assert(timing.samples>=13);
    assert(times.at(-1)<2,"Save only the acquired prefix, before the first fit");
   }
   await page.getByRole("dialog",{name:"Live acquisition stopped"}).getByRole("button",{name:"No"}).click();
   assert.equal(downloads,Number(save));
   await page.close();
  }
 }finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
