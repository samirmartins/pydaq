const assert = require("node:assert/strict");
const {chromium} = require("playwright");
(async()=>{
  const browser=await chromium.launch({executablePath:process.env.CHROMIUM_PATH,args:["--no-sandbox","--disable-dev-shm-usage"]});
  try {
    const page=await browser.newPage({viewport:{width:1360,height:800}});
    await page.goto(process.argv[2]);
    await page.waitForSelector('[data-runtime-layer="2"]',{timeout:75000});
    await page.click("[data-gd-channels] summary");
    await page.locator("[data-gd-channels]").getByRole("checkbox",{name:"A3"}).check();
    await page.click("[data-gd-channels] summary");
    await page.fill("[data-gd-ts]",".001");
    await page.fill("[data-gd-dur]","6");
    await page.click('[data-plot-mode="realtime"]');
    await page.click("[data-footer-cta]");
    const receipt=page.getByRole("status",{name:"Session complete",exact:true});
    await receipt.getByRole("button",{name:"OK"}).click({timeout:25000});
    const plotted=page.locator("[data-rendered-points]");
    const full=Number(await plotted.getAttribute("data-rendered-points"));
    assert(full>500 && full<12002,"A large two-channel recording uses its peak envelope");
    const overlay=page.locator("[data-gd-plot] .u-over");
    const box=await overlay.boundingBox();
    await page.mouse.move(box.x+box.width*.45,box.y+box.height*.45);
    await page.mouse.down();
    await page.mouse.move(box.x+box.width*.50,box.y+box.height*.45,{steps:6});
    await page.mouse.up();
    await page.waitForFunction(limit=>Number(document.querySelector("[data-rendered-points]").dataset.renderedPoints)<limit/2,full,{timeout:5000});
    await page.getByRole("button",{name:"Reset view",exact:true}).click();
    await page.waitForFunction(expected=>Number(document.querySelector("[data-rendered-points]").dataset.renderedPoints)===expected,full,{timeout:4000});
    await page.getByRole("button",{name:"More plot options"}).click();
    const [file]=await Promise.all([page.waitForEvent("download"),page.getByRole("button",{name:"Export ZIP",exact:true}).click()]);
    await file.saveAs(process.argv[3]);
  } finally {await browser.close();}
})().catch(error=>{console.error(error);process.exitCode=1});
