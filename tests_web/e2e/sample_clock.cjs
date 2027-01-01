const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
const esbuild = require("esbuild");
const source = fs.readFileSync("virtual_lab/src/utils/stream_plot.ts", "utf8");
const code = esbuild.transformSync(source, {loader:"ts", format:"cjs"}).code;
let now=0, next;
const sandbox={module:{exports:{}}, performance:{now:()=>now},
  requestAnimationFrame:cb=>{next=cb;return 1;}, cancelAnimationFrame:()=>{next=null;}};
vm.runInNewContext(code,sandbox);
const {startPlotStream} = sandbox.module.exports;
for (const times of [[0,.125,.25,.375], [.5,1,1.5], [0,2], [0,.0005,.001,.0015,1.24,8.8]]) {
  let shown=0, done=false;
  now=0;next=null;
  const handle=startPlotStream({targets:[{x:times,ys:[times],plot:{setSeriesData(x){shown=x.length;}}}],
    totalSamples:times.length, realtime:true, onFinish:()=>{done=true;}});
  const advance = t => {now=t;const cb=next;next=null;cb?.(now);};
  for(const t of [...new Set([0,...times.map(x=>x*1000-0.01).filter(x=>x>=0),...times.map(x=>x*1000)])].sort((a,b)=>a-b)) {
    advance(t);
    assert.equal(shown,times.filter(x=>x*1000<=t).length,JSON.stringify({times,t,shown}));
    assert.equal(done,t>=times.at(-1)*1000);
  }
  assert(!handle.isRunning());
}
