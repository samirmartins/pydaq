const {chromium}=require("playwright"),assert=require("node:assert/strict");
(async()=>{
 const browser=await chromium.launch({executablePath:process.env.CHROMIUM_PATH,args:["--no-sandbox","--disable-dev-shm-usage"]});
 try{
  // The release uses decimal points even when the browser locale uses commas.
  const page=await browser.newPage({viewport:{width:1360,height:800},locale:"pt-BR"});
  await page.addInitScript(()=>{
    const fill=CanvasRenderingContext2D.prototype.fillText;
    CanvasRenderingContext2D.prototype.fillText=function(t,...args){(this.canvas.labels??=new Set()).add(String(t));
      const pos=new DOMPoint(args[0],args[1]).matrixTransform(this.getTransform());
      if(pos.y>this.canvas.height*.75&&pos.x>70)(this.canvas.bottomInk??={})[String(t)]=[pos.x,pos.y];
      return fill.call(this,t,...args);};
  });
  await page.goto(process.argv[2]);await page.waitForSelector('[data-runtime-layer="2"]',{timeout:60000});
  await page.fill("[data-gd-ts]",".05");await page.fill("[data-gd-dur]","3");await page.click("[data-plot-mode=end]");await page.click("[data-footer-cta]");
  const win=page.locator(".release-standard-plot"),canvas=win.locator("canvas");await canvas.waitFor();
  const raster=await canvas.evaluate(c=>{
   const pixels=c.getContext("2d").getImageData(0,Math.round(c.height*.46),c.width,1).data;
   const count=(r,g,b)=>{let n=0;for(let i=0;i<pixels.length;i+=4)if(pixels[i]===r&&pixels[i+1]===g&&pixels[i+2]===b&&pixels[i+3]===255)n++;return n;};
   return {major:count(191,205,215),minor:count(216,225,231),labels:[...c.labels]};
  });
  // The packaged Qt plot spans six half-second intervals with four lighter divisions per interval.
  assert(raster.major>=5&&raster.minor>=20,JSON.stringify(raster));
  assert(raster.labels.includes("2.5"),JSON.stringify(raster.labels));
  const anchors=await canvas.evaluate(c=>{
   const box=c.getBoundingClientRect(),frame=c.closest("[role=dialog]").getBoundingClientRect();
   const over=c.parentElement.querySelector(".u-over").getBoundingClientRect();
   return Object.fromEntries([["plotBounds",[over.left-frame.left,over.right-frame.left]],...Object.entries(c.bottomInk).map(([k,[x,y]])=>[k,[x+box.left-frame.left,y+box.top-frame.top]])]);
  });
  assert(Math.abs(anchors["0.5"][0]-239)<=9 && Math.abs(anchors["3"][0]-920)<=9,"Time-axis endpoints: "+JSON.stringify(anchors));
  assert(anchors["Time (s)"][1]-anchors["1.5"][1]>=14,"Axis title must not overlap its tick labels: "+JSON.stringify(anchors));
  assert.equal(await win.locator(".pydaq-dialog-footer").isVisible(),false,"Native plots have no second footer for browser export actions");
  const more=win.getByRole("button",{name:"More plot options"});assert(await more.isVisible());
  assert(!(await win.getByRole("button",{name:"Export ZIP",exact:true}).isVisible()));await more.click();
  assert(await win.getByRole("button",{name:"Export ZIP",exact:true}).isVisible());await more.click();
  await win.locator("[data-gd-plot] .u-over").click({button:"right"});
  assert(await win.getByRole("button",{name:"Plant Reference"}).isVisible());
  await page.keyboard.press("Escape");await page.click('[data-nav-op="send"]');await page.selectOption("[data-sd-preset]","file");
  await page.setInputFiles("[data-sd-file]",{name:"signal.dat",mimeType:"text/plain",buffer:Buffer.from(Array.from({length:60},(_,j)=>Math.floor(j/8)%2?5:0).join("\n"))});
  await page.click("[data-plot-mode=end]");await page.click("[data-footer-cta]");
  const generated=page.locator(".release-standard-plot canvas");await generated.waitFor();
  const codes=await generated.evaluate(c=>[...c.labels].filter(v=>/^\d+$/.test(v)&&+v>5).map(Number).sort((a,b)=>a-b));
  assert.deepEqual(codes,[51,102,153,204,255],"The right axis labels actual Arduino duty codes");
 }finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
