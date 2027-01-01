import type { PydaqPlotCanvas } from "../components/plot_canvas";

export interface StreamSeriesTarget {
  plot: PydaqPlotCanvas;
  x: number[];
  ys: (number | null)[][];
}

export interface StreamOptions {
  targets: StreamSeriesTarget[];
  totalSamples: number;
  realtime: boolean;
  /** Recorded sample timestamps, in seconds. Defaults to the first plot clock. */
  time?: number[];
  duration?: number;
  startTime?: number;
  onProgress?: (shown: number, total: number) => void;
  onFinish?: (stoppedEarly: boolean, shown: number) => void;
}

export interface StreamHandle {
  stop: () => void;
  destroy: () => void;
  isRunning: () => boolean;
}

/**
 * Progressively streams plot data sample-by-sample when Plot data = "Real time",
 * or renders immediately when Plot data = "At the end".
 */
export function startPlotStream(opts: StreamOptions): StreamHandle {
  const total = Math.max(0, opts.totalSamples);
  if (!opts.realtime || !total) {
    opts.onProgress?.(total, total);
    opts.onFinish?.(false, total);
    return {
      stop: () => {},
      destroy: () => {},
      isRunning: () => false,
    };
  }

  const time = opts.time ?? opts.targets[0].x;
  const end = 1000 * Math.max(time[total - 1], opts.duration ?? 0);
  let cursor = -1;
  let running = true;
  let frame = 0;

  const pushSlice = (count: number) => {
    for (const t of opts.targets) {
      const n = Math.min(count, t.x.length);
      t.plot.setSeriesData(
        t.x.slice(0, n),
        t.ys.map((arr) => arr.slice(0, n)),
      );
    }
    opts.onProgress?.(count, total);
  };

  const start = opts.startTime ?? performance.now();
  const tick = (now: number) => {
    if (!running) return;
    const elapsed = Math.max(0, now - start);
    let count = Math.max(0, cursor);
    while (count < total && time[count] * 1000 <= elapsed) count++;
    if (count > cursor) {
      cursor = count;
      pushSlice(cursor);
    }
    if (cursor < total || elapsed < end) frame = requestAnimationFrame(tick);
    else {
      running = false;
      opts.onFinish?.(false, cursor);
    }
  };
  tick(performance.now());

  return {
    stop: () => {
      if (!running) return;
      running = false;
      cancelAnimationFrame(frame);
      opts.onFinish?.(true, cursor);
    },
    destroy: () => {
      running = false;
      cancelAnimationFrame(frame);
    },
    isRunning: () => running,
  };
}

/** Release a worker batch on its original clock; closing the view cancels the pending frame. */
export function sampleClock(time: number[], startTime: number, signal: AbortSignal,
    update: (shown: number) => void, duration = 0): Promise<boolean> {
  if (signal.aborted) return Promise.resolve(false);
  return new Promise(resolve => {
    let stream: StreamHandle;
    const stop = () => stream.stop();
    signal.addEventListener("abort", stop, {once:true});
    stream = startPlotStream({targets:[], totalSamples:time.length, time, duration, startTime, realtime:true,
      onProgress:update, onFinish:stopped => {
        signal.removeEventListener("abort", stop);
        resolve(!stopped);
      }});
  });
}
