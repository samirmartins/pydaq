import { BasicSession } from "../sim/basic";
import type { AppState } from "../state";
import { showStates } from "../views/bench_bar";

export interface RuntimeStateEvent {
  type: "layer" | "progress";
  layer: number;
  stage: string;
  message: string;
  detail?: string;
  completed?: number;
}

interface PendingRpc {
  resolve: (value: unknown) => void;
  reject: (reason: unknown) => void;
}

export class PyodideRuntimeClient {
  private worker!: Worker;
  private nextId = 1;
  private pending = new Map<number, PendingRpc>();
  public layer = 0;
  public stage = "init";
  public message = "Preparing scientific runtime…";

  private pid?: BasicSession;
  constructor(private onStatus: (evt: RuntimeStateEvent) => void, private state: AppState, private bench: () => object) {
    this.start();
  }

  private fail(message: string): void {
    this.worker.terminate();
    for (const rpc of this.pending.values()) rpc.reject(new Error(message));
    this.pending.clear();
    this.stage = "error";
    this.layer = 0;
    this.onStatus({ type: "progress", stage: "error", layer: 0, message });
  }

  public restart(): void {
    this.pid = undefined;
    this.state.lastStep = null;
    this.fail("Worker stopped. Current calculation cancelled.");
    this.stage = "init";
    this.onStatus({ type: "progress", stage: "init", layer: 0, message: "Restarting runtime…" });
    this.start();
  }

  private start(): void {
    this.worker = new Worker("./assets/pyodide_worker.js", { type: "module" });
    const worker = this.worker;
    const failed = () => {
      if (worker === this.worker) this.fail("Scientific worker failed.");
    };
    worker.addEventListener("error", failed);
    worker.addEventListener("messageerror", failed);
    worker.addEventListener("message", (event: MessageEvent) => {
      if (worker !== this.worker) return;
      const data = event.data;
      if (data?.stage === "error") {
        this.fail(data.detail || data.message);
        return;
      }
      if (!data) return;
      if (data.type === "layer" || data.type === "progress") {
        this.layer = data.layer;
        this.stage = data.stage;
        this.message = data.message;
        this.onStatus(data as RuntimeStateEvent);
        return;
      }
      if (typeof data.id === "number") {
        const entry = this.pending.get(data.id);
        if (!entry) return;
        this.pending.delete(data.id);
        if (data.ok) {
          entry.resolve(data.result);
        } else {
          entry.reject(new Error(String(data.error || "Worker call failed")));
        }
      }
    });
  }

  public call<T = unknown>(method: string, params: Record<string, unknown> = {}): Promise<T> {
    if (this.stage === "error") return Promise.reject(new Error("Restart the scientific runtime."));
    const id = this.nextId++;
    return new Promise<T>((resolve, reject) => {
      this.pending.set(id, {
        resolve: (value) => resolve(value as T),
        reject,
      });
      this.worker.postMessage({ id, method, params });
    });
  }

  // A synchronous fit cannot process cancellation messages. Isolate it from the bench.
  public async offlineSearch(args: Record<string, unknown>, signal: AbortSignal) {
    const search = new PyodideRuntimeClient(() => {}, this.state, this.bench);
    const cancel = () => search.fail("Search cancelled.");
    signal.addEventListener("abort", cancel, { once: true });
    try {
      return await search.engineCall("run_offline_search", args);
    } finally {
      signal.removeEventListener("abort", cancel);
      search.worker.terminate();
    }
  }

  public async engineCall<T = any>(method: string, args: Record<string, any> = {}): Promise<T> {
    const bench = this.bench();
    if (method === "reset_plant") this.pid = undefined;
    if (method === "pid_live_start") {
      // Keep each PID session on the same engine, including retuning and export.
      const transferFunction = args.mode === "simulation" && ("numerator" in args || "denominator" in args);
      this.pid = this.layer || transferFunction || "calibration_equation_uv" in args ? undefined : new BasicSession(this.state, {
        type:"PID", kp:2, ki:1.5, kd:.05, setpoint:2.5, ...args,
      });
      if (this.pid) return {ok:true, ts:args.ts} as T;
    }
    if (this.pid) {
      if (method === "pid_live_update") return this.pid.update(args) as T;
      if (method === "pid_export") return this.pid.export() as T;
      if (method === "pid_live_step") {
        const result = this.pid.step(args);
        showStates(this.state, this.pid.plant.state);
        return result as T;
      }
    }
    if (!this.layer && ((method === "run_get_data" && !args.filter) || method === "run_send_data"
        || (method === "run_step_response" && (args.stimulus?.kind ?? args.stimulus_kind ?? "step") === "step"))) {
      const session = new BasicSession(this.state, args);
      const result = session.run(method);
      showStates(this.state, session.plant.state);
      if (method === "run_step_response") this.state.lastStep = result;
      return result as T;
    }
    const step = this.state.lastStep;
    const reuse = args.use_last_step || args.excitation_source === "last_step";
    const response = await this.call<{result:T; physical?:number[]}>("engine_call", {
      method, args: { ...args, _bench: bench, _step: reuse ? step && {time:step.time, input:step.input, output:step.output, stimulus_kind:step.stimulus_kind,step_time_s:step.step_time_s,step_route:step.step_route} : undefined },
    });
    if (response.physical && JSON.stringify(bench) === JSON.stringify(this.bench())) {
      showStates(this.state, response.physical);
      if (method === "run_step_response") this.state.lastStep = response.result;
    }
    return response.result;
  }
}
