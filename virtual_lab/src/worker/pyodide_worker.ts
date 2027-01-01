interface RuntimeConfig {
  cacheVersion: string;
  pyodideBaseUrl: string;
  wheelsBaseUrl: string;
  wheels: {
    sysidentpy: string;
    control: string;
    pyncbt: string;
  };
  pydaqPkgUrl: string;
}

interface WorkerRequest {
  id: number;
  method: string;
  params?: Record<string, unknown>;
}

const appRootUrl = new URL("..", self.location.href).href;

function resolveAppUrl(rel: string): string {
  return new URL(rel, appRootUrl).href;
}

async function loadConfig(): Promise<RuntimeConfig> {
  const resp = await fetch(resolveAppUrl("./runtime-config.json"));
  if (!resp.ok) {
    throw new Error(`Failed to load runtime-config.json (${resp.status})`);
  }
  return resp.json();
}

function progress(completed: number, stage: string, message: string): void {
  self.postMessage({ type: "progress", layer: completed >= 3 ? 1 : 0, completed, stage, message });
}

// Pyodide and micropip fetch their own dependencies inside this worker.
async function cachePackages(cfg: RuntimeConfig): Promise<void> {
  if (!self.caches) return;
  const prefix = "pydaq-runtime:" + appRootUrl + ":";
  const name = prefix + cfg.cacheVersion;
  const cache = await caches.open(name);
  for (const key of await caches.keys()) {
    if (key.startsWith(prefix) && key !== name) await caches.delete(key);
  }
  const network = self.fetch.bind(self);
  const roots = [cfg.pyodideBaseUrl, cfg.wheelsBaseUrl].map(resolveAppUrl);
  self.fetch = async (input, init) => {
    const request = new Request(input, init);
    if (request.method !== "GET" || !roots.some(root => request.url.startsWith(root))) {
      return network(request);
    }
    const cached = await cache.match(request).catch(() => undefined);
    if (cached) return cached;
    const response = await network(request);
    if (response.status === 200) await cache.put(request, response.clone()).catch(() => {});
    return response;
  };
}

async function initialize() {
  const cfg = await loadConfig();
  await cachePackages(cfg).catch(() => {});
  const pyodideUrl = resolveAppUrl(cfg.pyodideBaseUrl);
  progress(1, "boot", "Loading Python runtime…");
  const mod = await import(/* @vite-ignore */ new URL("pyodide.mjs", pyodideUrl).href);
  const py = await mod.loadPyodide({ indexURL: pyodideUrl });

  progress(2, "numpy", "Loading NumPy and PYDAQ…");
  await py.loadPackage(["numpy", "micropip", "packaging"]);

  const pkgResp = await fetch(resolveAppUrl(cfg.pydaqPkgUrl));
  if (!pkgResp.ok) {
    throw new Error(`Failed to fetch pydaq package archive (${pkgResp.status})`);
  }
  const pkgBytes = new Uint8Array(await pkgResp.arrayBuffer());
  py.FS.writeFile("/tmp/pydaq_pkg.zip", pkgBytes);
  await py.runPythonAsync(`
import sys, zipfile
with zipfile.ZipFile('/tmp/pydaq_pkg.zip', 'r') as zf:
    zf.extractall('/home/pyodide')
if '/home/pyodide' not in sys.path:
    sys.path.insert(0, '/home/pyodide')
from pydaq_web_worker.worker_bootstrap import install_runtime_stubs
install_runtime_stubs()
`);
  progress(3, "scipy", "Loading SciPy…");
  await py.loadPackage(["scipy"]);
  const wheels = resolveAppUrl(cfg.wheelsBaseUrl);
  const install = async (...files: string[]) => {
    py.globals.set("_wheel_urls", files.map(file => new URL(file, wheels).href));
    await py.runPythonAsync(`
import micropip
await micropip.install(list(_wheel_urls), deps=False)
`);
  };
  progress(4, "sysidentpy", "Loading SysIdentPy…");
  await install(cfg.wheels.sysidentpy);
  progress(5, "pyncbt", "Loading control and NCbT…");
  await install(cfg.wheels.control, cfg.wheels.pyncbt);
  progress(6, "bench", "Preparing the virtual laboratory…");
  await py.runPythonAsync(`
import numpy, scipy.signal, scipy.linalg, sysidentpy, control, pyncbt
from pydaq.system_identification import SystemIdentification
from pydaq.data_driven_control import DataDrivenControl
from pydaq.pid_control import PIDControl
from pydaq_web_worker.worker_bootstrap import _get_engine
_session = _get_engine()
`);
  self.postMessage({ type: "layer", layer: 2, stage: "ready", completed: 7, message: "Scientific runtime ready" });
  return py;
}

const startup = initialize();
void startup.catch(err => {
  self.postMessage({ type: "progress", stage: "error", layer: 0, message: "Startup failed", detail: String(err) });
});

async function handleRpc(req: WorkerRequest): Promise<unknown> {
  const py = await startup;
  if (req.method === "self_check") {
    const jsonText = await py.runPythonAsync(`
from pydaq_web_worker.worker_bootstrap import verify_runtime_self_check
verify_runtime_self_check()
`);
    return JSON.parse(String(jsonText));
  }
  if (req.method === "parse_lqr_reference" || req.method === "parse_signal_file") {
    const decoder = req.method === "parse_lqr_reference" ? "parse_lqr_reference" : "parse_signal_file";
    py.globals.set("_native_file_text", String(req.params?.text ?? ""));
    const jsonText = await py.runPythonAsync(`
from pydaq_web_worker.worker_bootstrap import ${decoder}
${decoder}(_native_file_text)
`);
    return JSON.parse(String(jsonText));
  }
  if (req.method === "engine_call") {
    const rpcMethod = String(req.params?.method || "");
    const rpcArgs = req.params?.args ?? {};
    py.globals.set("_rpc_method", rpcMethod);
    py.globals.set("_rpc_params", JSON.stringify(rpcArgs));
    const jsonText = await py.runPythonAsync(`
from pydaq_web_worker.worker_bootstrap import engine_call
engine_call(_rpc_method, _rpc_params)
`);
    return JSON.parse(String(jsonText));
  }
  throw new Error(`Unknown worker method: ${req.method}`);
}

function rpcMessage(error: unknown): string {
  const message = error instanceof Error ? error.message : String(error);
  if (!message.startsWith("Traceback (most recent call last):")) return message;
  // Keep the final Python exception, including multiline validation guidance.
  const exceptions = Array.from(message.matchAll(/^([\w.]+Error): /gm));
  const last = exceptions.at(-1);
  return last ? message.slice(last.index! + last[0].length).trim() : "Scientific operation failed.";
}

// Pyodide globals and the session engine must never be shared by simultaneous calls.
let queue = Promise.resolve();
self.addEventListener("message", (event: MessageEvent<WorkerRequest>) => {
  const req = event.data;
  if (!req || typeof req.id !== "number") return;
  queue = queue.then(() => handleRpc(req)).then(
    (result) => self.postMessage({ id: req.id, ok: true, result }),
    (err) => self.postMessage({ id: req.id, ok: false, error: rpcMessage(err) }),
  );
});
