const assert = require("node:assert/strict");
const fs = require("node:fs/promises");
const JSZip = require("jszip");
const { chromium } = require("playwright");

(async () => {
  const browser = await chromium.launch({
    executablePath: process.env.CHROMIUM_PATH,
    args: ["--no-sandbox", "--disable-dev-shm-usage"],
  });
  try {
    const page = await browser.newPage({viewport: {width: 1360, height: 800}, acceptDownloads: true});
    await page.goto(process.argv[2]);
    await page.waitForSelector('[data-runtime-layer="2"]', {timeout: 45000});
    const upload = (selector, contents) => page.locator(selector).setInputFiles({
      name: "reference.dat", mimeType: "text/plain", buffer: Buffer.from(contents),
    });
    for (const [family, count] of [["arduino", 1], ["nidaq", 2]]) {
      await page.selectOption("[data-family-select]", family);
      await page.click('[data-nav-op="lqr"]');
      await page.click('[data-lqr-mode="simulation"]');
      await page.click("[data-lqr-edit-matrices]");
      await page.fill("[data-lqr-m]", String(count));
      await page.press("[data-lqr-m]", "Tab");
      await page.click("[data-lqr-apply-matrices]");
      await page.fill("[data-lqr-ts]", "0.05");
      await page.check("[data-lqr-ref-yes]");
      await page.click("[data-lqr-playback] summary");
      await page.click('[data-plot-mode="off"]');
      await page.check('[data-save-radio="yes"]');

      const states = [[1, 2], [3, 4], [5, 6], [7, 8]];
      const inputs = Array.from({length: 4}, (_, i) =>
        count === 1 ? [0.25 * (i + 1)] : [0.25 * (i + 1), 0.5 * (i + 1)]);
      const encode = rows => rows.map(row => row.join(" ")).join("\n");
      const expected = rows => Array.from({length: 5}, (_, i) => rows[Math.min(i, rows.length - 1)]);
      for (const [xRows, uRows] of [[states, inputs.slice(0, 2)], [states.slice(0, 2), inputs]]) {
        await page.click("[data-lqr-edit-ref]");
        if (await page.locator('[data-ref-tab="manual"]').getAttribute("aria-selected") === "true") {
          await page.click('[data-ref-tab="file"]');
        }
        await upload("[data-lqr-ref-file]", encode(xRows));
        await upload("[data-lqr-eq-file]", encode(uRows));
        await page.getByText("Different trajectory lengths. Check the two files.", {exact: true}).waitFor();
        assert(await page.locator("[data-lqr-apply-ref]").isEnabled(),
          family + ": the desktop length warning must not disable explicit application");
        await page.click("[data-lqr-apply-ref]");
        assert.equal(await page.inputValue("[data-lqr-dur]"), "0.2");

        const [file] = await Promise.all([
          page.waitForEvent("download", {timeout: 10000}),
          page.click("[data-footer-cta]"),
        ]);
        const zip = await JSZip.loadAsync(await fs.readFile(await file.path()));
        const meta = JSON.parse(await zip.file("timing.json").async("string"));
        assert.equal(meta.samples, 5);
        assert.equal(meta.complete, true);
        const rows = async name => (await zip.file(name).async("string")).trim().split("\n")
          .map(line => line.split(",").map(Number));
        assert.deepEqual(await rows("x_ref.dat"), expected(xRows));
        assert.deepEqual(await rows("u_eq.dat"), expected(uRows));
      }
    }
  } finally {
    await browser.close();
  }
})().catch(error => { console.error(error); process.exit(1); });
