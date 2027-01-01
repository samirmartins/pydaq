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
    const desktop = {width:1360, height:800};
    const compact = {width:1024, height:547};
    const page = await browser.newPage({acceptDownloads:true, viewport:desktop});
    await page.goto(process.argv[2]);
    await page.waitForSelector('[data-runtime-layer="2"]', {timeout:45000});
    const cases = [
      ["off", "native-vector.dat", "# Resistance: 1 Ω\n0\t5 0e0 +5.0 # applied levels\n", [[0,0],[5,5],[0,0],[5,5]]],
      ["end", "native-columns.dat", "0 5\n5 0\n0 5\n5 0\n", [[0,5],[5,0],[0,5],[5,0]]],
      ["realtime", "streamed-columns.dat", "5 0\n0 5\n5 0\n0 5\n", [[5,0],[0,5],[5,0],[0,5]]],
      ["off", "classic-cr.dat", "0 5\r5 0\r0 5\r5 0\r", [[0,5],[5,0],[0,5],[5,0]]],
    ];
    assert.equal(cases.length, 4);
    const chooseFile = async (name, text) => {
      const picking = page.waitForEvent("filechooser");
      await page.getByRole("button", { name:"Browse", exact:true }).click();
      await (await picking).setFiles({ name, mimeType:"text/plain", buffer:Buffer.from(text, "utf8") });
    };
    const ready = () => page.waitForFunction(() => !document.querySelector("[data-footer-cta]").disabled);
    const readZip = async file => JSZip.loadAsync(await fs.readFile(await file.path()));
    const dat = async (zip, name) => (await zip.file(name).async("string")).trim().split(/\r?\n/)
      .filter(row => !row.startsWith("#")).map(row => row.trim().split(/[,\s]+/).map(Number));

    for (const [family, secondPin, pins] of [
      ["arduino", "D4", ["D2","D4"]],
      ["nidaq", "/ao1", ["ao0","ao1"]],
    ]) {
      await page.setViewportSize(desktop);
      await page.selectOption("[data-family-select]", family);
      await page.click('[data-nav-op="send"]');
      await page.click("[data-sd-ch-summary]");
      await page.locator(`[data-sd-channel][value$="${secondPin}"]`).check();
      await page.locator("[data-sd-picker]").evaluate(picker => { picker.open = false; });
      await page.fill("[data-sd-ts]", ".05");
      await page.check("[data-sd-savetime]");
      const cta = page.locator("[data-footer-cta]");
      for (const [mode, name, text, expected] of cases) {
        await page.click(`[data-plot-mode="${mode}"]`);
        await chooseFile(name, text);
        await page.waitForFunction(() => !document.querySelector("[data-footer-cta]").disabled, undefined, {timeout:1500})
          .catch(async error => { throw new Error(`${family}/${name} rejected: ${await page.locator("[data-sd-error]").innerText()}`, {cause:error}); });
        const summary = page.locator("[data-summary-list] .summary-item");
        const row = label => summary.filter({has:page.getByText(label, {exact:true})}).locator("strong");
        const columns = name === "native-vector.dat" ? "1 column" : "2 columns";
        assert.equal(await row("Signal file").textContent({timeout:1200}), name);
        assert.equal(await row("Signal").textContent({timeout:1200}), `4 samples × ${columns}`);
        assert.equal(await row("Duration").textContent({timeout:1200}), "0.2 s");
        assert.equal(await row("Range").textContent({timeout:1200}), "0 to 5 V");
        assert.match(await row("Save to").textContent({timeout:1200}), /Browser downloads/);
        const timingDownload = page.waitForEvent("download", {timeout:7000});
        await cta.click();
        const nativeTiming = await timingDownload;
        assert.match(nativeTiming.suggestedFilename(), /^signal_generation_\d{4}-\d{2}-\d{2}_\d{2}-\d{2}-\d{2}\.zip$/);
        const zip = await readZip(nativeTiming);
        const time = (await dat(zip, "time.dat")).flat();
        assert.equal(time.length,4);
        for (let index=0;index<time.length;index++) assert(Math.abs(time[index]-index*.05)<1e-12);
        const timing = JSON.parse(await zip.file("timing.json").async("string"));
        assert(timing.complete && timing.valid);
        assert.equal(timing.samples,4);
        const plot = page.locator(".release-standard-plot");
        if (mode !== "off") await plot.getByRole("button", {name:"More plot options"}).click();
        const replayButton = mode === "off" ? page.locator("[data-sd-complete]") : plot.getByRole("button", {name:"Export ZIP"});
        const [replayZip] = await Promise.all([
          page.waitForEvent("download", {timeout:7000}),
          replayButton.click({timeout:5000}),
        ]);
        assert.match(replayZip.suggestedFilename(), /^signal_generation_replay_\d{4}-\d{2}-\d{2}_\d{2}-\d{2}-\d{2}\.zip$/);
        const files = await readZip(replayZip);
        assert.deepEqual(await dat(files,"input.dat"),expected);
        const replay = require("node:path").join(process.argv[3], family+"-"+name);
        await fs.writeFile(replay, await files.file("input.dat").async("string"));
        const routing=JSON.parse(await files.file("routing.json").async("string"));
        assert.deepEqual(routing.outputs.map(name=>name.split("/").at(-1)),pins);
        if (mode !== "off") {
          await page.keyboard.press("Escape");
          await page.locator("[data-sd-result]").waitFor({state:"detached"});
        }
      }
      // Close the output-only workflow: stop actual writes, save the partial
      // timing and applied commands, then use Browse to run exactly those rows.
      await page.setViewportSize(compact);
      const filename = await page.getByLabel("Signal file path", {exact:true}).boundingBox();
      const browse = await page.getByRole("button", {name:"Browse", exact:true}).boundingBox();
      assert(filename.width > browse.width, "The selected filename needs more room than the Browse button at the compact size");
      for (const mode of ["off", "realtime"]) {
        await page.click(`[data-plot-mode="${mode}"]`);
        const original = "0 5\n5 0\n".repeat(56);
        await chooseFile("long-waveform.dat", original);
        await ready();
        const saved = page.waitForEvent("download", {timeout:7000});
        await cta.click();
        const plot = page.locator(".release-standard-plot");
        if (mode === "realtime") {
          await page.waitForFunction(() => Number(
            document.querySelector("[data-sd-stream-msg]")?.textContent.match(/Sending sample (\d+)/)?.[1]) >= 5);
          await plot.getByRole("button", {name:"Stop", exact:true}).click();
        } else {
          await page.waitForFunction(() => Number(document.querySelector("[data-sample-count]")?.dataset.sampleCount) >= 5);
          await page.getByRole("button", {name:"Stop", exact:true}).click();
        }
        const partial = await readZip(await saved);
        const partialRows = (await dat(partial, "time.dat")).flat();
        const receipt = JSON.parse(await partial.file("timing.json").async("string"));
        assert(partialRows.length >= 5 && partialRows.length < 112, JSON.stringify(receipt));
        assert.equal(receipt.samples, partialRows.length);
        assert(!receipt.complete && !receipt.valid);
        for (let i=0;i<partialRows.length;i++) assert(Math.abs(partialRows[i] - i*.05) < 1e-12);
        if (mode === "realtime") {
          assert.match(await page.locator("[data-sd-stream-msg]").innerText(), /Stopped at sample/);
          await plot.getByRole("button", {name:"More plot options"}).click();
        } else {
          await page.locator("[data-sampled-operation]").waitFor({state:"detached"});
          assert.equal(await plot.count(), 0, "Off never opens an output plot");
          continue; // Off saves timing on Stop without an additional replay UI.
        }
        const exportPartial = plot.getByRole("button", {name:"Export ZIP"});
        await exportPartial.waitFor({timeout:4000});
        const [transport] = await Promise.all([page.waitForEvent("download"), exportPartial.click()]);
        const replayZip = await readZip(transport);
        const timingBytes = await partial.file("time.dat").async("nodebuffer");
        assert.deepEqual(await replayZip.file("time.dat").async("nodebuffer"), timingBytes);
        await fs.writeFile(require("node:path").join(process.argv[3], family+"-partial-times.dat"), timingBytes);
        assert.deepEqual((await dat(replayZip, "time.dat")).flat(), partialRows);
        const expected = Array.from({length:partialRows.length}, (_, i) => (i%2 ? [5,0] : [0,5]));
        assert.deepEqual(await dat(replayZip, "input.dat"), expected);
        const partialText = await replayZip.file("input.dat").async("string");
        await page.keyboard.press("Escape");
        await page.click('[data-plot-mode="off"]');
        await chooseFile("reopen-partial.dat", partialText);
        await ready();
        const reSaved = page.waitForEvent("download", {timeout:7000});
        await cta.click();
        const replayed = await readZip(await reSaved);
        assert.deepEqual((await dat(replayed, "time.dat")).flat(), partialRows);
        const replayedReceipt = JSON.parse(await replayed.file("timing.json").async("string"));
        assert(replayedReceipt.complete && replayedReceipt.valid);
        const [confirmed] = await Promise.all([page.waitForEvent("download"), page.locator("[data-sd-complete]").click()]);
        assert.deepEqual(await dat(await readZip(confirmed), "input.dat"), expected);
      }

      await chooseFile("above-range.dat", "0 5.01\n5 0\n");
      await page.waitForSelector('[data-sd-error]:has-text("outside")');
      assert(await cta.isDisabled());
      await chooseFile("empty-utf8.dat", "# Étalonnage 測定\n");
      await page.waitForSelector('[data-sd-error]:has-text("empty")');
      assert(await cta.isDisabled());
      await chooseFile("wrong-width.dat", "0 5 0\n5 0 5\n");
      await page.waitForSelector('[data-sd-error]:has-text("number of finite signal columns")');
      assert(await cta.isDisabled());
      await chooseFile("single-scalar.dat","5\n");
      await page.waitForSelector('[data-sd-error]:has-text("at least two finite numeric")');
      assert(await cta.isDisabled());
    }
  } finally {
    await browser.close();
  }
})().catch(error => { console.error(error); process.exit(1); });
