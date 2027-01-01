const assert = require("node:assert/strict");
const { chromium } = require("playwright");

(async () => {
  const browser = await chromium.launch({
    executablePath: process.env.CHROMIUM_PATH,
    args: ["--no-sandbox", "--disable-dev-shm-usage"],
  });
  try {
    const page = await browser.newPage({viewport:{width:1360,height:800}});
    await page.goto(process.argv[2]);
    await page.waitForSelector('[data-runtime-layer="2"]',{timeout:45000});
    for (const family of ["arduino","nidaq"]) {
      await page.selectOption("[data-family-select]",family);
      await page.click('[data-nav-op="lqr"]');
      await page.click('[data-lqr-mode="simulation"]');
      await page.click("[data-lqr-edit-matrices]");
      await page.click("[data-lqr-apply-matrices]");
      await page.check("[data-lqr-ref-yes]");
      await page.click("[data-lqr-edit-ref]");
      await page.click('[data-ref-tab="file"]');
      const modal = page.getByRole("dialog",{name:"PYDAQ / LQR Control / Reference"});
      const client = await modal.boundingBox();
      const context = modal.locator(".pydaq-dialog-side");
      const contextText = async () => (await context.innerText()).replace(/\s+/g, " ").trim();
      assert.match(await contextText(), /^REFERENCE DATA X_ref 2 columns U_eq 2 columns /);
      const state = modal.getByRole("textbox",{name:"X_ref file",exact:true});
      const input = modal.getByRole("textbox",{name:"U_eq file (optional)",exact:true});
      const browseState = modal.getByRole("button",{name:"Browse X_ref file",exact:true});
      const browseInput = modal.getByRole("button",{name:"Browse U_eq file",exact:true});
      const description = "The file must contain one column per channel. 1 Row = Fixed Regulator | Mutiple Rows = Trajectory.";
      const rects = [
        [modal.locator(".lqr-reference-files"),[9,132,810,426]],
        [modal.locator(".lqr-reference-file-panel"),[20,143,788,405]],
        [modal.getByText(description,{exact:true}),[48,171,732,17]],
        [modal.getByText("X_ref file",{exact:true}),[48,212,106,30]],
        [state,[160,216,529,21]],
        [browseState,[695,212,85,30]],
        [modal.getByText("U_eq file (optional)",{exact:true}),[48,248,106,30]],
        [input,[160,252,529,21]],
        [browseInput,[695,248,85,30]],
      ];
      for (const [selector, expected] of rects) {
        const rect = await selector.boundingBox({timeout:2000});
        assert(rect, family + " must present the released control: " + selector);
        assert.deepEqual([rect.x-client.x,rect.y-client.y,rect.width,rect.height].map(Math.round),expected);
      }

      const choose=async(button,name,text)=>{
        const event=page.waitForEvent("filechooser",{timeout:3000});
        await button.press("Enter");
        await (await event).setFiles({name,mimeType:"text/plain",buffer:Buffer.from(text)});
      };
      await choose(browseState,"desired-states.dat","1 2\n");
      await modal.getByText("Loaded a fixed reference.",{exact:true}).waitFor();
      assert.equal(await state.inputValue(),"desired-states.dat");
      assert.equal(await input.inputValue(),"");
      assert.equal(await contextText(),"REFERENCE DATA X_ref Fixed U_eq Zero input");
      await choose(browseInput,"feedforward.dat","0.25 0.5\n");
      await modal.getByText("Loaded a fixed reference.",{exact:true}).waitFor();
      assert.equal(await input.inputValue(),"feedforward.dat");
      assert.equal(await contextText(),"REFERENCE DATA X_ref Fixed U_eq Fixed");
      assert(await modal.getByRole("button",{name:"Apply reference",exact:true}).isEnabled());
      await modal.getByRole("tab",{name:"Fixed Values (Manual)"}).click();
      await modal.getByRole("tab",{name:"Trajectory via File (.dat/.txt)"}).click();
      assert.equal(await state.inputValue(),"desired-states.dat");
      assert.equal(await input.inputValue(),"feedforward.dat");
      await modal.getByRole("button",{name:"Clear equilibrium file",exact:true}).press("Enter");
      assert.equal(await input.inputValue(),"");
      assert.equal(await modal.evaluate(el=>el.ownerDocument.activeElement.dataset.refBrowse),"inputs");
      assert(await modal.getByRole("button",{name:"Apply reference",exact:true}).isEnabled());
      await choose(browseState,"state-path.dat","1 2\n3 4\n5 6\n7 8\n");
      await modal.getByText("Loaded 4 trajectory samples.",{exact:true}).waitFor();
      await choose(browseInput,"shorter-input.dat","0.25 0.5\n0.5 1\n");
      const warning = "Different trajectory lengths. Check the two files.";
      await context.getByText(warning,{exact:true}).waitFor({timeout:2000});
      assert.equal(await contextText(),"REFERENCE DATA X_ref 4 rows U_eq 2 rows " + warning);
      assert(await modal.getByRole("button",{name:"Apply reference",exact:true}).isEnabled());
      await choose(browseState,"shorter-state.dat","1 2\n3 4\n");
      await choose(browseInput,"input-path.dat","0.25 0.5\n0.5 1\n0.75 1.5\n1 2\n");
      await context.getByText(warning,{exact:true}).waitFor({timeout:2000});
      assert.equal(await contextText(),"REFERENCE DATA X_ref 2 rows U_eq 4 rows " + warning);
      if (process.env.PYDAQ_REFERENCE_FILE_SCREENSHOTS) {
        await modal.screenshot({path:process.env.PYDAQ_REFERENCE_FILE_SCREENSHOTS + "/" + family + ".png"});
      }
      await modal.getByRole("button",{name:"Cancel",exact:true}).click();
      await modal.waitFor({state:"detached"});
    }
  } finally {await browser.close();}
})().catch(error=>{ console.error(error); process.exit(1); });
