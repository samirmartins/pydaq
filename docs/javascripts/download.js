// Select a download locally. The static pip link also works without JavaScript.
(async () => {
  const { repository, release } = document.currentScript.dataset;
  const link = document.getElementById("desktop-download");
  const format = document.getElementById("desktop-download-format");
  if (!link || !format || !repository || !release) return;

  const hints = navigator.userAgentData;
  const agent = navigator.userAgent;
  if (hints?.mobile || /Android|iPhone|iPad|iPod|CrOS/i.test(agent)) return;

  const platform = hints?.platform?.toLowerCase();
  const windows = platform ? platform === "windows" : /Windows NT/i.test(agent);
  const linux = platform ? platform === "linux" : /Linux/i.test(agent);
  if (!windows && !linux) return;

  let hardware;
  try {
    hardware = await hints?.getHighEntropyValues?.(["architecture", "bitness", "wow64"]);
  } catch {
    // Some browsers withhold architecture hints. Use any explicit legacy information.
  }
  const legacy = agent + " " + navigator.platform;
  if (hardware?.architecture ? hardware.architecture !== "x86"
      : /\b(?:arm\w*|aarch64|riscv\w*|ppc\w*|s390x|i[3-6]86)\b/i.test(legacy)) return;
  if (hardware?.bitness === "32" && !(windows && hardware.wow64)) return;

  const file = windows ? "windows-x86_64.exe" : "linux-x86_64.AppImage";
  link.href = repository + "/releases/download/" + release + "/PYDAQ-" + release + "-" + file;
  link.textContent = windows ? "Download for Windows" : "Download AppImage";
  format.textContent = windows ? ".exe · x86-64" : "Linux · x86-64";
  format.hidden = false;
  link.setAttribute("aria-describedby", format.id);
})();
