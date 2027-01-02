const assert = require("node:assert/strict");
const {chromium} = require("playwright");

(async () => {
  const browser = await chromium.launch({executablePath:process.env.CHROMIUM_PATH,
    args:["--no-sandbox","--disable-dev-shm-usage"]});
  try {
    const page=await browser.newPage({viewport:{width:1360,height:800}});
    await page.addInitScript(()=>{
      const send=Worker.prototype.postMessage;
      window.testIdent={switchOnFit:null,switched:false,reply:null};
      Worker.prototype.postMessage=function(message,...args) {
        if(message?.params?.method!=="run_get_model"||!window.testIdent.switchOnFit)
          return send.call(this,message,...args);
        const action=window.testIdent.switchOnFit;
        window.testIdent.switchOnFit=null;
        const watch=({data})=>{
          if(data?.id!==message.id)return;
          this.removeEventListener("message",watch);
          window.testIdent.reply=Boolean(data.ok && data.result?.result?.syspy_b64);
        };
        this.addEventListener("message",watch);
        const result=send.call(this,message,...args);
        queueMicrotask(()=>{
          if(action==="operation")document.querySelector('[data-nav-op="get"]').click();
          else {
            const select=document.querySelector("[data-family-select]");
            select.value="arduino";select.dispatchEvent(new Event("change",{bubbles:true}));
          }
          window.testIdent.switched=true;
        });
        return result;
      };
    });
    await page.goto(process.argv[2]);
    await page.waitForSelector('[data-runtime-layer="2"]',{timeout:45000});
    const configure = async () => {
      await page.click('[data-nav-op="model"]');
      await page.check('[data-save-radio="no"]');
      await page.click('[data-plot-mode="off"]');
      await page.click("[data-open-exc-preview]");
      await page.uncheck("[data-prbs-auto]");
      await page.fill("[data-sig-bits]","5");
      await page.click("[data-prbs-apply]");
      await page.fill("[data-gm-ts]","0.02");
      await page.fill("[data-gm-dur]","2.4");
    };
    for(const [family,action] of [["arduino","operation"],["nidaq","board"]]) {
      await page.selectOption("[data-family-select]",family);
      await configure();
      const baseline=await page.evaluate(()=>window.__PYDAQ_VIRTUAL_LAB__.getState().modelHistory.length);
      await page.evaluate(action=>{window.testIdent={switchOnFit:action,switched:false,reply:null};},action);
      await page.locator("[data-footer-cta]").press("Enter");
      await page.waitForFunction(()=>window.testIdent.switched && window.testIdent.reply!==null,null,{timeout:15000});
      assert.equal(await page.evaluate(()=>window.testIdent.reply),true,
        "The old fit must really complete; no worker reply is forged");
      const state=await page.evaluate(()=>window.__PYDAQ_VIRTUAL_LAB__.getState());
      assert.equal(state.activeOp,action==="operation"?"get":"model");
      assert.equal(state.boardFamily,"arduino");
      assert.equal(await page.locator("[data-gm-results]").count(),0,
        "A completed fit from a departed workbench must not interrupt the current workbench");
      assert.equal(state.modelHistory.length,baseline);
      assert.equal(state.lastModel,null);
      assert.doesNotMatch(await page.locator("[data-footer-status]").textContent(),/Identification complete/);
    }

    await configure();
    await page.locator("[data-footer-cta]").press("Enter");
    await page.locator("[data-gm-results]").waitFor({timeout:15000});
    assert(await page.evaluate(()=>Boolean(window.__PYDAQ_VIRTUAL_LAB__.getState().lastModel?.syspy_b64)),
     "A fresh fit from the current workbench remains available and exportable");
  } finally {
    await browser.close();
  }
})().catch(error=>{console.error(error);process.exitCode=1;});
