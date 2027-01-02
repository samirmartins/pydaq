const assert = require("node:assert/strict");
const {chromium} = require("playwright");
(async () => {
  const browser = await chromium.launch({executablePath:process.env.CHROMIUM_PATH,
    headless:true,args:["--no-sandbox","--disable-dev-shm-usage"]});
  try {
    const page = await browser.newPage({viewport:{width:1360,height:800}});
    const errors=[];
    page.on("pageerror",error=>errors.push(error.message));
    await page.addInitScript(() => {
      const clear=CanvasRenderingContext2D.prototype.clearRect;
      CanvasRenderingContext2D.prototype.clearRect=function(x,y,w,h) {
        if(x===0&&y===0&&w>=this.canvas.width&&h>=this.canvas.height){
          this.canvas.numericTicks=[];
          this.canvas.axisTitles={};
        }
        return clear.call(this,x,y,w,h);
      };
      const draw=CanvasRenderingContext2D.prototype.fillText;
      CanvasRenderingContext2D.prototype.fillText=function(text,x,y,...options) {
        if (/^-?\d+(\.\d+)?$/.test(text)) {
          const pos=new DOMPoint(x,y).matrixTransform(this.getTransform());
          (this.canvas.numericTicks ||= []).push([Number(text),Math.round(pos.x),Math.round(pos.y)]);
        }
        if (["Outputs (y)","States (x)","State Error (e)","Control Effort (u) [V]"].includes(String(text))) {
          const transform=this.getTransform(), m=this.measureText(text);
          const ys=[-m.actualBoundingBoxLeft,m.actualBoundingBoxRight].flatMap(dx=>
            [-m.actualBoundingBoxAscent,m.actualBoundingBoxDescent].map(dy=>
              new DOMPoint(x+dx,y+dy).matrixTransform(transform).y));
          (this.canvas.axisTitles ||= {})[text]=[Math.min(...ys),Math.max(...ys),this.canvas.height];
        }
        return draw.call(this,text,x,y,...options);
      };
    });
    await page.goto(process.argv[2]); await page.waitForSelector('[data-runtime-layer="2"]');
    await page.click('[data-nav-op="lqr"]'); await page.click('[data-lqr-mode="simulation"]');
    await page.getByLabel("Free (No limits)").check(); await page.click("[data-lqr-edit-matrices]");
    const first=page.locator('[data-mat="A"][data-r="0"][data-c="0"]'),below=page.locator('[data-mat="A"][data-r="1"][data-c="0"]');
    const matrices=page.locator('[data-lqr-matrices-modal]');
    const matrixFrame=await page.locator("[role=dialog]:has([data-lqr-matrices-modal])").boundingBox();
    const shapes=await matrices.locator(".matrix-grid-table").evaluateAll(nodes=>nodes.map(n=>{
      const r=n.getBoundingClientRect(),d=n.closest("[role=dialog]").getBoundingClientRect();
      return [r.x-d.x,r.y-d.y,r.width,r.height];
    }));
    for(const [i,target] of [[0,[28,211,788,70]],[1,[28,328,788,70]],[2,[28,445,788,70]]])
      shapes[i].forEach((v,j)=>assert(Math.abs(v-target[j])<=5,`LQR matrix ${i}: ${shapes[i]} vs desktop ${target}`));
    assert.equal(await matrices.locator('[data-mat="Q"][data-r="0"][data-c="0"]').inputValue(),"1.0");
    const spin=await matrices.locator("[data-lqr-n]").boundingBox();
    assert(Math.abs(spin.x-matrixFrame.x-227)<=3&&Math.abs(spin.width-192)<=3);
    const original=await first.inputValue();await first.focus();await page.keyboard.press("ArrowDown");
    assert(await below.evaluate(el=>el===document.activeElement),"ArrowDown selects the next matrix row, not the next coefficient value");
    assert.equal(await first.inputValue(),original);
    await page.waitForSelector("[data-lqr-stability]"); await page.click("[data-lqr-apply-matrices]");
    await page.check("[data-lqr-ref-yes]"); await page.click("[data-lqr-edit-ref]");
    const ref=page.locator("[data-lqr-ref-modal]");
    assert.deepEqual(await ref.locator(".lqr-vectors label").allTextContents(),["X_ref:","U_eq:"]);
    const tops=await ref.locator(".matrix-grid-table").evaluateAll(tables=>tables.map(t=>t.getBoundingClientRect().top-t.closest("[role=dialog]").getBoundingClientRect().top));
    assert(Math.abs(tops[0]-245)<12&&Math.abs(tops[1]-419)<12,"Published reference table tops: "+tops);
    assert.equal(await page.inputValue('[data-ueq="0"]'),"0.0");
    await page.locator('[data-xref="1"]').focus();await page.keyboard.press("ArrowUp");
    assert(await page.locator('[data-xref="0"]').evaluate(el=>el===document.activeElement),"The reference vector uses the same table navigation");
    for (const elem of ["0","1"]) await page.fill(`[data-xref="${elem}"]`,"20");
    await page.click("[data-lqr-apply-ref]"); await page.fill("[data-lqr-ts]",".05");
    await page.fill("[data-lqr-dur]","3"); await page.click("[data-lqr-playback] summary"); await page.click('[data-plot-mode="end"]');
    await page.click("[data-footer-cta]");
    const panel=page.locator('[data-lqr-results][data-shown="61"]');
    try {await panel.locator("canvas").last().waitFor({timeout:6000});}
    catch(error){throw Error(error.message+"; "+errors.join("; ")+"; "+await page.evaluate(()=>document.body.innerText.slice(-900)));}
    const ticks = await panel.locator("canvas").last().evaluate(c=>{
      const rows={}; for(const [value,x,y] of c.numericTicks||[]) {
        if(x>35&&x<c.width-5)(rows[y] ||= new Set()).add(value);
      }
      return Object.values(rows).map(row=>Array.from(row).sort((a,b)=>a-b));
    });
    assert(ticks.some(row=>JSON.stringify(row)===JSON.stringify([0,.5,1,1.5,2,2.5,3])),
      "AppImage time ticks, from 0 to 3 s in half-second intervals: "+JSON.stringify(ticks));
    const matched=await panel.locator("canvas").evaluateAll(cs=>cs.map(c=>{
      const frame=c.closest("[role=dialog]").getBoundingClientRect(), r=c.getBoundingClientRect();
      const rows={};for(const [v,x,y] of c.numericTicks||[])if(x>35&&x<c.width-5)(rows[y] ||= {})[v]=x+r.x-frame.x;
      const row=Object.values(rows).find(row=>[0,.5,1,1.5,2,2.5,3].every(v=>v in row));
      return row?[row[0],row[3]]:null;
    }));
    for(const range of matched) assert(range&&Math.abs(range[0]-103)<=5&&Math.abs(range[1]-921)<=5,
      "The released LQR desktop viewport includes data-dependent auto-padding: "+JSON.stringify(matched));
    const voltTicks=await panel.locator("canvas").evaluateAll(cs=>cs.map(c=>
      [...new Set((c.numericTicks||[]).filter(([_v,x])=>x<69&&x>40).map(([v])=>v))].sort((a,b)=>a-b)));
    assert.deepEqual(voltTicks,[[0,2,4],[6,8]],"Do not label ticks clipped by the desktop axis extent");
    const toolbar=await panel.locator(".pydaq-multiplot-toolbar").boundingBox();
    assert(await panel.getByRole("button",{name:"Save PNG",exact:true}).isVisible());
    assert(Math.abs(toolbar.height-30)<=2,"LQR shares the native compact toolbar");
    await panel.getByRole("button",{name:"Crosshair",exact:true}).click();
    assert.equal(await panel.getByRole("button",{name:"Crosshair",exact:true}).getAttribute("aria-pressed"),"true");
    await panel.getByRole("button",{name:"Crosshair",exact:true}).click();
    assert(await panel.getByRole("button",{name:"More plot options"}).isVisible(),"Keep browser-only recording/export available out of the primary toolbar actions");
    const [legend,other]=await panel.locator(".pydaq-plot-legend").first().locator("button").evaluateAll(els=>els.map(e=>e.getBoundingClientRect().x));
    assert(other-legend>400,"Channel legends belong to different halves of the chart");
    const area=await panel.locator("..").boundingBox();
    const status=await panel.locator("[data-plot-statusbar]").boundingBox();
    assert(status.y+status.height <= area.y+area.height+1,"The sample count must not be clipped");

    await page.keyboard.press("Escape");
    await panel.waitFor({state:"detached"});
    await page.setViewportSize({width:1024,height:547});
    await page.fill("[data-lqr-dur]","0.4");
    for(const axis of ["x","y","u","e"])await page.check(`[data-lqr-axis="${axis}"]`);
    await page.locator("[data-footer-cta]").press("Enter");
    const compact=page.locator('[data-lqr-results][data-shown="9"]');
    await compact.locator("canvas").last().waitFor();
    await page.waitForFunction(() => {
      const plots=[...document.querySelectorAll("[data-lqr-results] canvas")];
      return plots.length===4&&plots.every(canvas=>Object.keys(canvas.axisTitles||{}).length);
    });
    const fullTitles=await compact.locator("canvas").evaluateAll(plots=>plots.map(canvas=>canvas.axisTitles));
    assert.equal(Object.keys(Object.assign({},...fullTitles)).length,4);
    for(const titles of fullTitles)for(const [name,[top,bottom,height]] of Object.entries(titles))
      assert(top>=-1&&bottom<=height+1,`LQR cannot clip the ${name} title in its canvas`);
    const scrolled=page.getByRole("region",{name:"LQR results plots"});
    await scrolled.focus();
    await page.keyboard.press("End");
    await page.waitForFunction(()=>document.querySelector('[aria-label="LQR results plots"]').scrollTop>0);
    const navigation=await compact.getByRole("button",{name:"Save PNG",exact:true}).boundingBox();
    const viewport=await scrolled.boundingBox();
    assert(navigation.y>=viewport.y-1 && navigation.y+navigation.height<=viewport.y+viewport.height,
      "The plot toolbar remains available while the last chart is reached");
  } finally {await browser.close();}
})().catch(error=>{console.error(error);process.exitCode=1;});
