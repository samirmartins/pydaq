// The build prepends a content-addressed manifest before publishing this script.
const home = new URL(self.registration.scope);
const explicitIndex = new URL("index.html", home);
const prefix = "pydaq-build:" + home.href + ":";
const cacheName = prefix + manifest.build;
const runtimeCache = "pydaq-runtime:" + home.href + ":" + manifest.runtime;
const assets = new Map(Object.entries(manifest.files).map(([file, integrity]) => [
  file === "index.html" ? home.href : new URL(file, home).href, integrity,
]));
const runtimeRoots = [new URL("pyodide/", home).href, new URL("wheels/", home).href];

async function matchesIntegrity(response, integrity) {
  if (!response?.ok) return false;
  const digest = await crypto.subtle.digest("SHA-256", await response.clone().arrayBuffer());
  return integrity === "sha256-" + btoa(String.fromCharCode(...new Uint8Array(digest)));
}

self.addEventListener("install", event => {
  event.waitUntil((async () => {
    const cache = await caches.open(cacheName);
    const downloads = [];
    const reusable = [];
    try {
      for (const [url, integrity] of assets) {
        const response = runtimeRoots.some(root => url.startsWith(root))
          ? await caches.match(url, {cacheName: runtimeCache})
          : undefined;
        if (response && await matchesIntegrity(response, integrity)) {
          reusable.push([url, response]);
          continue;
        }
        if (response) await (await caches.open(runtimeCache)).delete(url);
        downloads.push(new Request(url, {cache: "no-cache", integrity, redirect: "error"}));
      }
      // Do not activate a partial deployment. Integrity also rejects mixed builds
      // when the server replaces files while this installation is in progress.
      await cache.addAll(downloads);
      for (const [url, response] of reusable) await cache.put(url, response);
    } catch (error) {
      await caches.delete(cacheName);
      throw error;
    }
  })());
});

self.addEventListener("activate", event => {
  event.waitUntil((async () => {
    for (const key of await caches.keys()) {
      if (key.startsWith(prefix) && key !== cacheName) await caches.delete(key);
    }
    await self.clients.claim();
  })());
});

self.addEventListener("fetch", event => {
  const request = event.request;
  if (request.method !== "GET") return;
  const url = new URL(request.url);
  const appNavigation = request.mode === "navigate" && url.origin === home.origin &&
    (url.pathname === home.pathname || url.pathname === explicitIndex.pathname);
  const key = appNavigation ? home.href : url.href;
  if (!assets.has(key)) return;
  event.respondWith(caches.match(key, {cacheName}).then(response => response ?? Response.error()));
});
