const { chromium } = require("playwright");
const fs = require("node:fs");
const [url,source,output] = process.argv.slice(2);

(async () => {
  const browser = await chromium.launch({
    executablePath: process.env.CHROMIUM_PATH,
    args: ["--no-sandbox", "--disable-dev-shm-usage"],
  });
  try {
    const page = await browser.newPage({ viewport: { width: 1360, height: 800 } });
    await page.goto(url);
    await page.waitForSelector('[data-runtime-layer="2"]', { timeout: 90000 });
    const reports = {};
    for (const [name, entry] of Object.entries(JSON.parse(fs.readFileSync(source, "utf8")))) {
      reports[name] = await page.evaluate(async ({recording, points, count, gain}) => {
        const call = window.__PYDAQ_VIRTUAL_LAB__.engineCall;
        const config = {
          recording, method: "ails", static_source: "imported",
          static_recording: { u: points.map(p => p[0]), y: points.map(p => p[1]),
            ...(gain ? {gain: points.map(p => p[2])} : {}) },
          count, include_static_gain: gain, degree: 2, inp_lag: 3, out_lag: 3, num_info_values: 6,
          information_criterion: "aic", shares: [60,20,20],
        };
        const direct = await call("run_pareto_analysis", config);
        const {job} = await call("run_pareto_analysis", {...config, cooperative: true});
        let frame = await call("pareto_advance", {job});
        for (let i = 0; i < 32 && !frame.result; i++) frame = await call("pareto_advance", {job});
        if (!frame.result) throw Error("The cooperative workbench fit did not publish a complete family");
        return [direct.report, frame.result.report];
      }, {recording: entry.recording, points: entry.static, count: entry.count ?? 10, gain: entry.gain ?? false});
    }
    fs.writeFileSync(output, JSON.stringify(reports));
  } finally {
    await browser.close();
  }
})().catch(error => { console.error(error); process.exitCode = 1; });
