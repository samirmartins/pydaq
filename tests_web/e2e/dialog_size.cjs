const assert = require("node:assert/strict");

// Compare client areas after applying the web workbench's viewport margins.
module.exports = async function checkDialogSize(page, selector, width, height) {
  const viewport = page.viewportSize();
  const dialog = page.locator('[role="dialog"]:visible').filter({has: page.locator(selector)}).last();
  const box = await dialog.boundingBox({timeout:3000});
  const w = Math.min(width, viewport.width - 32);
  const h = Math.min(height, viewport.height * .9);
  assert(Math.abs(box.width / w - 1) <= .05 && Math.abs(box.height / h - 1) <= .05,
    selector + " expected " + w + " x " + h + ", got " + box.width + " x " + box.height);
};
