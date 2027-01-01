const assert=require("node:assert/strict");
const {chromium}=require("playwright");
(async()=>{
 const browser=await chromium.launch({executablePath:process.env.CHROMIUM_PATH,args:["--no-sandbox","--disable-dev-shm-usage"]});
 try{
  const page=await browser.newPage();await page.goto(process.argv[2]);
  for(const [width,height] of [[1280,720],[1366,768],[1360,800],[1920,1080]]){
   await page.setViewportSize({width,height});
   for(const family of ["arduino","nidaq"]){
    await page.selectOption("[data-family-select]",family);
    for(const op of ["get","send","step","model","pid","lqr","ddc"]){
     await page.click('[data-nav-op="'+op+'"]');
     const shell=await page.locator("[data-pydaq-shell]").boundingBox();
     async function rect(selector){
      const b=await page.locator(selector).boundingBox();
      assert(b,selector+" is visible");
      return [b.x-shell.x,b.y-shell.y,b.width,b.height].map(Math.round);
     }
     const x=shell.width-1360;
     const ni=family==="nidaq";
     for(const [selector,bounds] of [
      [".pydaq-rail-logo",[14,16,214,70]],
      [".pydaq-header-title",[266,16,654+x,36]],
      ["[data-family-select]",[930+x,16,90,36]],["[data-device-select]",[1030+x,16,ni?150:165,36]],
      ["[data-refresh-devices]",[(ni?1186:1201)+x,17,ni?88:73,34]],["[data-help-btn]",[1284+x,17,52,34]],
     ]) assert.deepEqual(await rect(selector),bounds,[width,height,family,op,selector].join(" · "));
     const discovery=page.getByRole("link",{name:"Experiments & Plant Reference",exact:true});
     const labRect=await discovery.boundingBox();
     assert(labRect && labRect.x>=shell.x && labRect.x+labRect.width<shell.x+242 && labRect.y+labRect.height<=shell.y+shell.height,
       "The web-specific discovery remains visible in the rail without shifting the native header");
     const y={get:127,send:169,step:211,model:253,pid:330,lqr:372,ddc:414};
     assert.deepEqual(await rect('[data-nav-op="'+op+'"]'),[14,y[op],214,36]);
     assert.deepEqual(await rect('[data-tool-btn="benchmark"]'),[14,491,214,36]);
     assert.deepEqual(await rect('[data-tool-btn="hardware"]'),[14,533,214,36]);
     assert.deepEqual(await rect('[data-tool-btn="docs"]'),[14,575,214,36]);
    }
   }
  }
 }finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
