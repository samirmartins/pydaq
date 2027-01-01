// Change a checkable pin menu without temporarily emptying its selection.
module.exports = async (menu, pin) => {
  await menu.locator("summary").click();
  await menu.getByRole("checkbox",{name:pin,exact:true}).check();
  // Snapshot values before unchecking changes the indices of the checked inputs.
  const selected = await menu.locator("input:checked").evaluateAll(inputs => inputs.map(input => input.value));
  for (const value of selected) {
    if (value !== pin) await menu.getByRole("checkbox", {name:value, exact:true}).uncheck();
  }
  await menu.locator("summary").click();
};
