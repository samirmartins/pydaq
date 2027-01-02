import { PydaqPlotCanvas, type PlotSeries } from "./plot_canvas";
import type { ViewContext } from "../views/context";
import { sampleClock } from "../utils/stream_plot";

/** Present collection on its sample clock, even if the final plot is deferred or disabled. */
export async function collectSamples(pane: HTMLElement, title: string, time: number[],
    duration: number, series: PlotSeries[] = [], external?: AbortSignal): Promise<boolean> {
  if (!pane.isConnected || external?.aborted) return false;
  pane.querySelector("[data-sampled-operation]")?.remove();
  const box = document.createElement("section");
  box.className = "pydaq-section";
  box.dataset.sampledOperation = "";
  box.innerHTML = '<strong></strong> <span role="status" data-sample-count></span> <progress></progress> <button class="pydaq-btn" type="button" data-sample-stop>Stop</button>';
  box.querySelector("strong")!.textContent=title;
  pane.prepend(box);
  box.scrollIntoView({block:"nearest"});
  const status=box.querySelector<HTMLElement>("[data-sample-count]")!;
  const progress=box.querySelector("progress")!, stop=box.querySelector("button")!;
  progress.max=time.length;
  const controller=new AbortController();
  const abort=()=>controller.abort();
  external?.addEventListener("abort",abort,{once:true});
  stop.onclick=abort;
  const graph = series.length ? new PydaqPlotCanvas({x:[],xLabel:"Experiment time (s)",yLabel:"Voltage (V)",
    title, series:series.map(s=>({...s,data:[]})),height:190,live:true,desktopAxes:true,releaseGrid:true}) : undefined;
  if(graph)box.append(graph.element);
  // A new operation/plant can replace the workbench while its worker result is pending.
  const observer=new MutationObserver(()=>{if(!box.isConnected)abort();});
  observer.observe(document.body,{subtree:true,childList:true});
  try {
    const completed = await sampleClock(time,performance.now(),controller.signal,shown=>{
      progress.value=shown;
      status.dataset.sampleCount=String(shown);
      status.textContent=`${shown} / ${time.length} samples · ${(time[shown-1] ?? 0).toFixed(3)} / ${duration.toFixed(3)} s`;
      graph?.setSeriesData(time.slice(0,shown),series.map(s=>s.data.slice(0,shown)));
    },duration);
    return completed && box.isConnected;
  } finally {
    external?.removeEventListener("abort",abort);
    observer.disconnect(); graph?.destroy(); box.remove();
  }
}

/** End/Off defer drawing, not acquisition. Do not publish uncollected data. */
export async function waitForAcquisition(pane: HTMLElement, ctx: ViewContext, title: string,
    time: number[], duration: number, force = false): Promise<boolean> {
  if (!force && ctx.state.plotMode === "realtime") return true;
  const completed = await collectSamples(pane,title,time,duration);
  if (!completed && pane.isConnected) ctx.setFooterStatus(`${title} stopped.`);
  return completed;
}
