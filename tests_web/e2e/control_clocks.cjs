const assert = require("node:assert/strict");
const {chromium} = require("playwright");
(async () => {
  const browser = await chromium.launch({executablePath:process.env.CHROMIUM_PATH, args:["--no-sandbox","--disable-dev-shm-usage"]});
  try {
    const page = await browser.newPage({viewport:{width:1360,height:800}});
    const errors=[];page.on("pageerror",e=>errors.push(String(e)));
    await page.addInitScript(()=>{
      const send=Worker.prototype.postMessage;
      window.workerControl={epochs:{},first:[],lead:0};
      Worker.prototype.postMessage=function(msg,...args){
        if(!["ddc_start","ddc_next"].includes(msg?.params?.method))return send.call(this,msg,...args);
        const inspect=({data})=>{
          if(data.id!==msg.id)return;
          this.removeEventListener("message",inspect);
          const frame=data.result?.result;
          if(!frame)return;
          const clock=window.workerControl,now=performance.now();
          if(frame.phase==="collection_ready"||frame.phase==="control_ready"){
            const key=frame.phase==="collection_ready"?"collect":"control";
            clock.epochs[key]=now;
            clock.first.push([frame.phase,frame[key]?.time.length??0]);
          }else{
            const key=frame.control?"control":"collect",last=frame[key]?.time.at(-1);
            if(Number.isFinite(last)&&clock.epochs[key]!==undefined)
              clock.lead=Math.max(clock.lead,last*1000-(now-clock.epochs[key]));
          }
        };
        this.addEventListener("message",inspect);
        return send.call(this,msg,...args);
      };
    });
    await page.goto(process.argv[2]);
    await page.waitForSelector('[data-runtime-layer="2"]',{timeout:90000});
    // Observe publication inside the browser, not Playwright's retry interval.
    await page.evaluate(()=>{ window.controlClock={pid:[],ddc:[]}; new MutationObserver(entries=>{
      const p=document.querySelector("[data-pid-results]");
      if(p && !window.controlClock.pid.length)window.controlClock.pid.push(Number(p.dataset.cycles));
      const d=document.querySelector("[data-ddc-phase]");
      if(!d)return;
      for(const m of entries) if(m.target===d && (m.attributeName==="data-ddc-phase" || m.attributeName==="data-count")){
        const x=[d.dataset.ddcPhase,Number(d.dataset.count||0),performance.now()];
        if(!window.controlClock.ddc.length||window.controlClock.ddc.at(-1)[0]!==x[0]||window.controlClock.ddc.at(-1)[1]!==x[1])window.controlClock.ddc.push(x);
      }
    }).observe(document.body,{subtree:true,attributes:true,childList:true});});
    await page.click('[data-nav-op="pid"]'); await page.fill("[data-pid-ts]",".005");
    await page.click("[data-footer-cta]"); await page.locator("[data-pid-results]").waitFor();
    assert.equal(await page.evaluate(()=>window.controlClock.pid[0]),1,"Only the initial scan exists when PID playback opens");
    await page.click("[data-pid-close]");
    await page.click('[data-nav-op="ddc"]'); await page.click('[data-ddc-mode="simulation"]');
    await page.click("[data-ddc-design-details] summary"); await page.selectOption("[data-ddc-src]","prbs");
    await page.fill("[data-ddc-ts]",".01"); await page.click("[data-footer-cta]");
    await page.fill("[data-ddc-session-duration]","1.5");
    await page.click('[data-ddc-tab="control"]'); await page.fill("[data-ddc-session-control-time]","1.03");
    await page.click("[data-ddc-start]");
    await page.locator('[data-ddc-phase="done"]').waitFor({timeout:15000});
    const trace=await page.evaluate(()=>window.controlClock.ddc);
    const start=trace.find(([phase])=>phase==="starting")[2], collecting=trace.filter(([phase])=>phase==="collect");
    assert(collecting.length>2);
    for(const [,count,now] of collecting)assert((count-1)*10 <= now-start+20,`Released ${count} DDC samples after ${now-start} ms`);
    const estimated=trace.find(([phase])=>phase==="estimate")[2],done=trace.at(-1)[2];
    assert(estimated-start>=1480 && done-estimated>=1010);
    const worker=await page.evaluate(()=>window.workerControl);
    assert.deepEqual(worker.first,[["collection_ready",0],["control_ready",0]]);
    assert(worker.lead<=12,`The NCbT worker advanced ${worker.lead} ms beyond its wall-clock epoch`);
    assert.deepEqual(errors,[]);
    console.log(JSON.stringify({ddcCollectMs:estimated-start,ddcDesignAndControlMs:done-estimated,first:collecting[0]}));
  } finally {await browser.close();}
})().catch(e=>{console.error(e);process.exit(1);});
