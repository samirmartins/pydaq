const assert=require("node:assert/strict");
const {chromium}=require("playwright");
(async()=>{
 const browser=await chromium.launch({executablePath:process.env.CHROMIUM_PATH,args:["--no-sandbox","--disable-dev-shm-usage"]});
 try{
  const page=await browser.newPage();await page.goto(process.argv[2]);
  await page.waitForSelector('[data-runtime-layer="2"]',{timeout:90000});
  for(const [w,h,form] of [[1360,800,728],[1280,720,634],[1366,768,728],[1920,1080,728]]){
   await page.setViewportSize({width:w,height:h});
   const half=(form-10)/2,right=267+half+10,radio=Math.ceil((half-10)/2),plot=Math.floor((half-20)/3);
   for(const family of ["arduino","nidaq"]){
    await page.selectOption("[data-family-select]",family);
    await page.click('[data-nav-op="get"]');
    const client=await page.locator("[data-pydaq-shell]").boundingBox();
    const tests=[
     ["[data-form-pane] h3",0,[267,87,form,38]],
     ["[data-gd-channels] summary",0,[267,165,half,36]],
     [family==="arduino"?"[data-gd-adc]":"[data-gd-term]",0,[right,165,half,36]],
     ["[data-form-pane] h3",1,[267,211,form,38]],
     ["[data-gd-ts]",0,[267,289,half,38]],
     ["[data-gd-dur]",0,[right,289,half,38]],
     ["label:has([data-gd-filter-off])",0,[right,337,radio,30]],
     ["[data-form-pane] h3",2,[267,377,form,38]],
     ['[data-form-pane] [data-plot-mode="realtime"]',0,[right,425,plot,36]],
     ['label:has([data-save-radio="yes"])',0,[right,471,radio,30]],
     ["[data-save-path]",0,[267,511,form-81,34]],
     ["[data-browse-path]",0,[267+form-71,511,71,34]],
     ["[data-form-pane] .pydaq-section div.pydaq-notice-warn",0,[267,555,form,32]],
    ];
    if (w===1360 && h===800) {
      const ruler=page.getByRole("img",{name:"Sample spacing ruler",exact:true});
      const rect=await ruler.boundingBox();
      assert(rect,"The first ten intervals are shown");
      // The released client shows the ten divisions from x=1044 through x=1308
      // and y=432 through y=452 with a one-line board title.
      assert.deepEqual([rect.x-client.x,rect.y-client.y,rect.width,rect.height].map(Math.round),[1044,432,265,21]);
      const spacing=page.locator("[data-summary-spacing]");
      assert.match(await spacing.innerText(),/0\s+250\s+500 ms/);
      await page.fill("[data-gd-ts]","0.0255");
      assert.match(await spacing.innerText(),/0\s+127.5\s+255 ms/);
      await page.fill("[data-gd-ts]","0.00425");
      assert.match(await spacing.innerText(),/0\s+21.25\s+42.5 ms/);
      await page.fill("[data-gd-ts]","0.05");
    }
    for(const [selector,index,expected] of tests){
      const b=await page.locator(selector).nth(index).boundingBox();
      assert(b,selector+" is visible");
      assert.deepEqual([b.x-client.x,b.y-client.y,b.width,b.height].map(Math.round),expected,[family,w,h,selector,index].join(" · "));
    }
   }
  }
 }finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
