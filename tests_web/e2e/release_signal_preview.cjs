const assert=require("node:assert/strict");
const {chromium}=require("playwright");
(async()=>{
 const b=await chromium.launch({executablePath:process.env.CHROMIUM_PATH,args:["--no-sandbox","--disable-dev-shm-usage"]});
 try{
  const p=await b.newPage({viewport:{width:1360,height:800}});
  await p.goto(process.argv[2]); await p.waitForSelector('[data-runtime-layer="2"]');
  await p.click('[data-nav-op="send"]');assert.equal(await p.innerText("[data-sd-ch-summary]"),"D2");
  const send=async text=>{await p.setInputFiles("[data-sd-file]",{name:"input.dat",mimeType:"text/plain",buffer:Buffer.from(text)});};
  await send("0\n5\n5\n0");
  const preview=p.getByRole("img",{name:"Signal file: 4 samples · digital 0/5 V"});
  const box=await preview.boundingBox({timeout:2500}); assert.equal(box.width,320);assert.equal(box.height,90);
  const d=await preview.locator("path").first().getAttribute("d");
  assert.match(d,/M14 72 H87 V36 H160 V36 H233 V72 H306/);
  assert(await p.isEnabled("[data-footer-cta]")); await send("-1\n5");
  await p.locator("[data-sd-error]").filter({hasText:/outside.*0.+5 V/i}).waitFor({state:"visible"});
  assert(await p.isDisabled("[data-footer-cta]"));
  await p.selectOption("[data-family-select]","nidaq");
  await p.selectOption("[data-device-select]",{label:"USB-6211 (Dev2)"});
  await send("-12\n0\n11");
  await p.locator("[data-sd-error]").filter({hasText:/outside.*output range/i}).waitFor({state:"visible"});
  assert(await p.isDisabled("[data-footer-cta]"));
 }finally{await b.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
