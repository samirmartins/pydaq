// Run the identical acquisition through the real Pyodide worker, without a new excitation.
const {chromium} = require("playwright");
const fs = require("node:fs");
const [url, input, output] = process.argv.slice(2);
(async () => {
  const browser = await chromium.launch({executablePath:process.env.CHROMIUM_PATH, headless:true,
    args:["--no-sandbox", "--disable-dev-shm-usage"]});
  try {
    const page = await browser.newPage({viewport:{width:1360, height:800}});
    await page.goto(url);
    await page.waitForSelector('[data-runtime-layer="2"]', {timeout:90000});
    const cases = JSON.parse(fs.readFileSync(input, "utf8"));
    const reports = {};
    for (const [name, spec] of Object.entries(cases)) {
      reports[name] = await page.evaluate(async ({recording,method}) => {
        const call = window.__PYDAQ_VIRTUAL_LAB__.engineCall;
        const setup = await call("preview_pareto_setup", {method, source:"poly", points:10,
          low:0, high:5, count:10, preview:5, gain:false, coefficients:[0, .5]});
        const fit = await call("run_pareto_analysis", {recording, method,
          static_source:"theoretical", static_recording:setup.curve, degree:2, inp_lag:3,
          out_lag:3, num_info_values:6, information_criterion:"aic", count:10, shares:[60,20,20]});
        return fit.report;
      }, spec.recording ? spec : {recording:spec,method:"merr"});
    }
    fs.writeFileSync(output, JSON.stringify(reports, null, 2));
  } finally {
    await browser.close();
  }
})().catch(error => { console.error(error); process.exitCode = 1; });
