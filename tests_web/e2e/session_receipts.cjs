const assert = require("node:assert/strict");
const {chromium} = require("playwright");

(async () => {
  const browser = await chromium.launch({executablePath: process.env.CHROMIUM_PATH, args:["--no-sandbox","--disable-dev-shm-usage"]});
  try {
    const page = await browser.newPage();
    await page.goto(process.argv[2]);
    await page.waitForSelector('[data-runtime-layer="2"]', {timeout: 45000});
    await page.click('[data-plot-mode=off]');
    await page.fill('[data-gd-dur]', '0.2');
    await page.click('[data-footer-cta]');
    const receipts = page.getByRole('status', {name:'Session complete'});
    await receipts.first().waitFor();
    await page.click('[data-gd-dur]');
    assert.equal(await receipts.count(), 1, 'Inspecting or changing the next experiment must not dismiss a result');
    const first = await receipts.first().innerText();
    await page.fill('[data-gd-dur]', '0.4');
    await page.click('[data-footer-cta]');
    await receipts.nth(1).waitFor({timeout: 5000});
    assert.notEqual(await receipts.nth(1).innerText(), first);
    await page.click('[data-nav-op=model]');
    await page.click('[data-open-model-settings]');
    // Receipts survive but must not cover a new foreground dialog or its controls.
    const foreground = await page.locator('.session-receipt button').first().evaluate(btn=>{
      const r=btn.getBoundingClientRect(), at=document.elementFromPoint(r.x+r.width/2,r.y+r.height/2);
      return !!at?.closest('[role=dialog], .pydaq-modal-backdrop');
    });
    assert(foreground, 'A later-opened dialog must be above the previous session receipts');
    await page.keyboard.press('Escape');
    assert.equal(await receipts.count(), 2);
    await receipts.first().getByRole('button', {name:'OK'}).click();
    assert.equal(await receipts.count(), 1);
    await receipts.first().getByRole('button', {name:'OK'}).press('Enter');
    assert.equal(await receipts.count(), 0);
  } finally { await browser.close(); }
})().catch(err=>{console.error(err);process.exitCode=1;});
