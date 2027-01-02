import uPlot from "uplot";
import { downloadDataUrl } from "../utils/download";
import { escapeHtml } from "../utils/math";
import { peakEnvelope } from "../utils/peak_envelope";

export const PYDAQ_INK = [
  "#005452",
  "#973909",
  "#214788",
  "#811C39",
  "#562E85",
  "#36550E",
  "#822256",
  "#644800",
  "#004E72",
  "#742A1C",
];

export interface PlotSeries {
  label: string;
  data: (number | null)[];
  color?: string;
  dash?: number[];
  scale?: "y" | "pwm";
  points?: boolean;
  pointShape?: "circle" | "square";
  /** "preceding" pairs each ADC sample with the command held since the previous scan. */
  stepMode?: boolean | "preceding";
  /** Each channel may be converted at a different time within the same scan. */
  clock?: number[];
  preciseGaps?: boolean;
  strokeWidth?: number;
  initiallyHidden?: boolean;
}

export interface PlotBand {
  startX: number;
  endX: number;
  fill: string;
  label?: string;
}

export interface PlotVLine {
  x: number;
  label?: string;
  color?: string;
  dash?: number[];
  strokeWidth?: number;
  labelBefore?: boolean;
}

export interface PlotOptions {
  title?: string;
  xLabel: string;
  yLabel: string;
  onPoint?: (index: number) => void;
  x: number[];
  series: PlotSeries[];
  height?: number;
  showPwmAxis?: boolean;
  pwmLabel?: string;
  bands?: PlotBand[];
  shadedYBand?: [number, number];
  yRange?: [number, number];
  vLines?: PlotVLine[];
  scatter?: boolean;
  hideToolbar?: boolean;
  hideLegend?: boolean;
  hideXLabel?: boolean;
  hideXValues?: boolean;
  desktopAxes?: boolean;
  releaseGrid?: boolean;
  /** Drawable-area margins for the desktop identification and static-analysis panels. */
  axisInsets?: {left: number; top: number; right: number; bottom: number};
  desktopTickLabels?: boolean;
  readableYTicks?: boolean;
  live?: boolean;
  /** Acquisition charts may clip their displayed envelope, never their raw values. */
  acquisitionEnvelope?: boolean;
  statusText?: string;
  onZoomX?: (min: number, max: number) => void;
  /** Desktop-linked plots retain time per pixel even with different axis widths. */
  xRangeSource?: PydaqPlotCanvas;
}

// Qt's linear axis adapts tick density to the square root of the drawable length.
function desktopTicks(low:number, high:number, pixels:number, vertical:boolean): number[] {
  const span=high-low;
  if (!(span>0 && Number.isFinite(span))) return [];
  const upper=span / Math.max(2.25, 2.25*Math.sqrt(Math.max(1,pixels)/300));
  const power=10 ** Math.floor(Math.log10(upper));
  let step=([5,2,1].find(m=>m*power<=upper) ?? 1)*power, offset=0;
  if(vertical) {
    const edge=8*span/Math.max(1,pixels), minStep=20*span/Math.max(1,pixels);
    const shown=(n:number,o:number)=> Math.floor((high-edge-o)/n)-Math.ceil((low+edge-o)/n)+1;
    if(step<minStep || shown(step,0)<2) {
      const base=10**Math.floor(Math.log10(step));
      const initialStep=step;
      outer:for(const m of [1,2,2.5,5,10,20,25,50,100]) {
        const n=m*base; if(n<initialStep)continue;
        for(const o of [0,n/2]) if(shown(n,o)>=2) {
          step=n; offset=o; if(n>=minStep)break outer;
          break;
        }
      }
    }
  }
  const values:number[]=[];
  for(let i=Math.ceil((low-offset)/step); i<=(high-offset)/step+1e-12 && values.length<256; i++) values.push(+(offset+i*step).toPrecision(12));
  return values;
}

// A full-size v0.0.9 plot has one lighter grid subdivision level. Short
// panels keep their separate readability rules; grid lines are not labels.
function releaseTicks(lo:number, hi:number, pixels:number, vertical:boolean) {
  const major=desktopTicks(lo,hi,pixels,vertical);
  const interval=major.length>=2?major[1]-major[0]:0;
  if (!(interval>0)) return {major,minor:[]};
  const decade=10**Math.floor(Math.log10(interval)+1e-10);
  const step=interval/(Math.round(interval/decade)===5?5:2);
  const minor:number[]=[];
  if (step*pixels/(hi-lo)>=2) {
    for(let k=Math.ceil(lo/step);k<=Math.floor(hi/step);k++){
      const value=+(k*step).toPrecision(12);
      if (!major.some(t=>Math.abs(t-value)<step*.01)) minor.push(value);
    }
  }
  return {major,minor};
}

function desktopRange(low:number,high:number,pixels:number):[number,number] {
  if(!Number.isFinite(low) || !Number.isFinite(high))return [0,1];
  const delta=high-low;
  if(!delta) return low===0 ? [-.5,.5] : [low-Math.abs(low)*.02,high+Math.abs(high)*.02];
  const pad=delta*Math.max(.02,Math.min(.1,1/Math.sqrt(Math.max(1,pixels))));
  return [low-pad,high+pad];
}

const steppedRightPath = uPlot.paths?.stepped ? uPlot.paths.stepped({ align: 1 }) : undefined;

export class PydaqPlotCanvas {
  public readonly element: HTMLDivElement;
  private plot: uPlot | null = null;
  private visible: boolean[] = [];
  private opts: PlotOptions;
  private resizeObs: ResizeObserver | null = null;
  private hostEl: HTMLDivElement;
  private crosshairEl: HTMLSpanElement | null = null;
  private statusEl: HTMLDivElement | null = null;
  private legendEl: HTMLDivElement | null = null;
  private crosshairEnabled = false;
  private windowSpanSec: number | null = null; // null = Full, 10, 30
  private syncingX = false;
  private externalRange?: [number, number];
  private statsTimer?: number;
  private envelopeFrame = 0;
  private envelopeUpdating = false;
  private envelopeView?: [number,number];

  constructor(opts: PlotOptions) {
    this.opts = { ...opts };
    this.visible = opts.series.map(s => !s.initiallyHidden);

    this.element = document.createElement("div");
    this.element.className = opts.hideToolbar ? "pydaq-plot-panel" : "pydaq-plot-wrap";

    if (!opts.hideToolbar) {
      const toolbar = document.createElement("div");
      toolbar.className = "pydaq-plot-toolbar";
      const liveBtns = opts.live
        ? `
          <div class="pydaq-plot-win-group" role="group" aria-label="Time window">
            <button type="button" class="btn-mini" data-win-span="full" aria-pressed="true">Full</button>
            <button type="button" class="btn-mini" data-win-span="10" aria-pressed="false">Last 10 s</button>
            <button type="button" class="btn-mini" data-win-span="30" aria-pressed="false">Last 30 s</button>
          </div>
        `
        : "";
      toolbar.innerHTML = `
        <div class="pydaq-plot-actions">
          <button type="button" class="btn-mini" data-plot-reset>Reset view</button>
          ${liveBtns}
          <button type="button" class="btn-mini" data-plot-crosshair-btn aria-pressed="false">Crosshair</button>
          <button type="button" class="btn-mini" data-plot-png>Save PNG…</button>
        </div>
        ${opts.title ? `<span class="pydaq-plot-title">${escapeHtml(opts.title)}</span>` : ""}
        <span class="pydaq-plot-crosshair" data-plot-crosshair aria-live="polite"></span>
      `;
      this.crosshairEl = toolbar.querySelector("[data-plot-crosshair]");
      this.element.appendChild(toolbar);

      toolbar.querySelector("[data-plot-reset]")!.addEventListener("click", () => this.resetView());
      const chBtn = toolbar.querySelector<HTMLButtonElement>("[data-plot-crosshair-btn]")!;
      chBtn.addEventListener("click", () => {
        this.setCrosshairEnabled(!this.crosshairEnabled);
        chBtn.setAttribute("aria-pressed", String(this.crosshairEnabled));
      });
      toolbar.querySelector("[data-plot-png]")!.addEventListener("click", () => this.exportPng());
      toolbar.querySelectorAll<HTMLButtonElement>("[data-win-span]").forEach((btn) => {
        btn.addEventListener("click", () => {
          const raw = btn.getAttribute("data-win-span");
          this.setTimeWindow(raw === "full" ? null : Number(raw));
          toolbar.querySelectorAll<HTMLButtonElement>("[data-win-span]").forEach((b) =>
            b.setAttribute("aria-pressed", String(b === btn)),
          );
        });
      });
    } else if (opts.title) {
      const titleDiv = document.createElement("div");
      titleDiv.className = "pydaq-panel-subtitle";
      titleDiv.textContent = opts.title;
      this.element.appendChild(titleDiv);
    }

    if (!opts.hideLegend && opts.series.length > 0) {
      this.legendEl = document.createElement("div");
      this.legendEl.className = "pydaq-plot-legend";
      this.renderLegend();
      this.element.appendChild(this.legendEl);
    }

    this.hostEl = document.createElement("div");
    this.hostEl.className = "pydaq-plot-host";
    if (opts.showPwmAxis) {
      this.hostEl.setAttribute("role", "img");
      this.hostEl.setAttribute("aria-label", opts.pwmLabel ?? "PWM (0–255)");
    }
    this.element.appendChild(this.hostEl);

    if (!opts.hideToolbar && (opts.live || opts.statusText || opts.xLabel === "Time (s)")) {
      this.statusEl = document.createElement("div");
      this.statusEl.className = "pydaq-plot-statusbar";
      this.statusEl.setAttribute("data-plot-statusbar", "true");
      this.statusEl.textContent = opts.statusText ?? "Samples 0";
      this.element.appendChild(this.statusEl);
    }

    this.mountPlot();
    this.resizeObs = new ResizeObserver(() => {
      if (!this.plot) return;
      const w = Math.max(220, Math.floor(this.hostEl.clientWidth));
      if (w > 0 && Math.abs(w - this.plot.width) > 4) {
        this.plot.setSize({ width: w, height: this.opts.height ?? 220 });
        if (this.opts.acquisitionEnvelope) this.queueEnvelopeDraw();
        else if(this.opts.releaseGrid)this.applyActiveXWindow();
      }
    });
    this.resizeObs.observe(this.hostEl);
  }

  private refreshStats(): void {
    window.clearTimeout(this.statsTimer);
    this.statsTimer = undefined;
    if (!this.statusEl || this.opts.statusText !== undefined) return;
    const x = this.opts.x;
    let text = `Samples ${x.length}`;
    if (x.length > 1 && this.opts.xLabel === "Time (s)") {
      const nominal = (x[x.length - 1] - x[0]) / (x.length - 1);
      const regular = this.opts.acquisitionEnvelope && nominal > 0 &&
        x.every((value, i) => i === 0 || Math.abs(value - x[i - 1] - nominal) < nominal * 1e-7);
      let period = nominal, gaps = 0;
      if (!regular) {
        const steps = new Float64Array(x.length - 1);
        for (let i = 0; i < steps.length; i++) steps[i] = x[i + 1] - x[i];
        steps.sort();
        const mid = steps.length >> 1;
        period = steps.length % 2 ? steps[mid] : (steps[mid - 1] + steps[mid]) / 2;
        const firstGap = steps.findIndex(step => step > 1.5 * period);
        gaps = firstGap < 0 ? 0 : steps.length - firstGap;
      }
      text += `  ·  Period ${Number((period * 1000).toPrecision(3))} ms  ·  Gaps ${gaps}`;
    }
    this.statusEl.textContent = text;
  }

  private renderLegend(): void {
    if (!this.legendEl) return;
    this.legendEl.innerHTML = "";
    this.opts.series.forEach((s, idx) => {
      const color = s.color ?? PYDAQ_INK[idx % PYDAQ_INK.length];
      const item = document.createElement("button");
      item.type = "button";
      item.className = "legend-toggle";
      item.setAttribute("data-legend-toggle", String(idx));
      item.setAttribute("aria-pressed", String(this.visible[idx] ?? true));
      const dashCss = s.dash ? `border-top:2px dashed ${color};background:transparent;height:0` : `background:${color}`;
      const symbolCss = s.pointShape ? `background:${color};width:8px;height:8px;border-radius:${s.pointShape==="circle"?"50%":"0"}` : dashCss;
      item.innerHTML = `<span class="legend-swatch" style="${symbolCss}"></span>${escapeHtml(s.label)}`;
      item.addEventListener("click", () => {
        this.visible[idx] = !this.visible[idx];
        item.setAttribute("aria-pressed", String(this.visible[idx]));
        item.classList.toggle("legend-off", !this.visible[idx]);
        this.plot?.setSeries(idx + 1, { show: this.visible[idx] });
      });
      this.legendEl!.appendChild(item);
    });
  }

  public setCrosshairEnabled(enabled: boolean): void {
    this.crosshairEnabled = enabled;
    if (!enabled && this.crosshairEl) this.crosshairEl.textContent = "";
    this.plot?.redraw();
  }

  public setTimeWindow(spanSec: number | null): void {
    this.windowSpanSec = spanSec;
    if (this.opts.acquisitionEnvelope) {
      this.envelopeView = undefined;
      this.queueEnvelopeDraw();
    } else this.applyActiveXWindow();
  }

  public setStatusText(text: string): void {
    this.opts.statusText = text;
    if (this.statusEl) this.statusEl.textContent = text;
  }

  private alignX(source: PydaqPlotCanvas, min: number, max: number): [number, number] {
    const from=source.plot?.over.getBoundingClientRect(), to=this.plot?.over.getBoundingClientRect();
    if (!from?.width || !to?.width) return [min,max];
    const unitsPerPixel=(max-min)/from.width;
    const left=min+(to.left-from.left)*unitsPerPixel;
    return [left,left+to.width*unitsPerPixel];
  }

  public setExternalXScale(min: number, max: number, source?: PydaqPlotCanvas): void {
    if (!this.plot || this.syncingX) return;
    if(source) {
      [min,max]=this.alignX(source,min,max);
      const current=this.plot.scales.x;
      if(Math.abs((current.min??Infinity)-min)<1e-9 && Math.abs((current.max??Infinity)-max)<1e-9)return;
      this.externalRange=[min,max];
    }
    this.syncingX = true;
    try {
      this.plot.setScale("x", { min, max });
    } finally {
      this.syncingX = false;
    }
  }

  public setHeight(height:number): void {
    const h = Math.max(64, Math.floor(height));
    if (!this.plot || this.plot.height === h) return;
    this.opts.height = h;
    this.plot.setSize({width:this.plot.width, height:h});
  }

  public getCanvas(): HTMLCanvasElement | null {
    return this.hostEl.querySelector("canvas");
  }

  public exportPng(): void {
    const canvas = this.getCanvas();
    if (!canvas) return;
    downloadDataUrl("plot.png", canvas.toDataURL("image/png"));
  }

  private get firstTime(): number {
    return this.opts.series.some(s => s.stepMode === "preceding") ? 0 : this.opts.x[0];
  }

  private buildDataArray(range?: [number,number], width = this.plot?.width ?? 560): uPlot.AlignedData {
    const xArr = this.opts.x.length ? this.opts.x : [0, 1];
    if (this.opts.acquisitionEnvelope && this.opts.x.length > width * 3) {
      const limits = range ?? [xArr[0], xArr[xArr.length - 1]];
      const display = this.opts.series.map(series =>
        peakEnvelope(series.clock ?? xArr, series.data, width, limits));
      const aligned = uPlot.join(display);
      this.hostEl.dataset.renderedPoints = String(aligned[0].length);
      return aligned;
    }
    if (this.opts.acquisitionEnvelope) this.hostEl.dataset.renderedPoints = String(this.opts.x.length);
    if (this.opts.x.length && this.opts.series.some(s => s.stepMode === "preceding")) {
      // Each command starts one scan earlier and lasts through its confirming read.
      // Arduino has no ADC sample at zero. NI sweep timestamps already start there.
      const addOrigin = xArr[0] > 0;
      const axis = addOrigin ? [0, ...xArr] : xArr;
      const columns = this.opts.series.map(s => {
        if (s.stepMode !== "preceding") return addOrigin ? [null, ...s.data] : s.data;
        const holds = s.data.slice(addOrigin ? 0 : 1);
        holds.push(s.data[s.data.length - 1]);
        return holds;
      });
      if (!this.opts.series.some(s => s.clock)) return [axis, ...columns];
      return uPlot.join(this.opts.series.map((s, i) => [
        s.clock ? [...(addOrigin ? [0] : []), ...s.clock.slice(0, s.data.length)] : axis, columns[i],
      ]));
    }
    if (this.opts.x.length && this.opts.series.some(series => series.clock)) {
      return uPlot.join(this.opts.series.map(series => [
        (series.clock ?? xArr).slice(0, series.data.length), series.data,
      ]));
    }
    const arrays: (number | null)[][] = [xArr];
    for (const s of this.opts.series) {
      const raw = s.data.length === xArr.length ? s.data : xArr.map((_, i) => s.data[i] ?? null);
      arrays.push(raw.map((v) => (typeof v === "number" && Number.isFinite(v) ? v : null)));
    }
    return arrays as uPlot.AlignedData;
  }

  private queueEnvelopeDraw(): void {
    if (this.envelopeFrame || !this.plot) return;
    this.envelopeFrame = window.requestAnimationFrame(() => {
      this.envelopeFrame = 0;
      const plot = this.plot;
      if (!plot) return;
      const range = this.envelopeView ?? this.activeXRange();
      const points = this.buildDataArray(range);
      this.envelopeUpdating = true;
      try {
        plot.batch(() => {
          plot.setData(points, !range);
          if (range) plot.setScale("x", {min: range[0], max: range[1]});
        });
      } finally { this.envelopeUpdating = false; }
    });
  }

  private activeXRange(): [number,number] | undefined {
    const x=this.opts.x;
    if(!this.plot||x.length<2)return;
    const source=this.opts.xRangeSource;
    const linked=source?.activeXRange();
    if(source&&linked)return this.alignX(source,...linked);
    const low=this.firstTime, high=x[x.length-1];
    if(this.windowSpanSec!=null&&high-low>this.windowSpanSec)return [high-this.windowSpanSec,high];
    return this.opts.desktopAxes
      ? desktopRange(low,high,this.opts.axisInsets ? this.plot.width-this.opts.axisInsets.left-this.opts.axisInsets.right : this.plot.width-90)
      : [Math.min(...x),Math.max(...x)];
  }

  private applyActiveXWindow(): void {
    const range=this.activeXRange();
    if(range&&this.plot) {
      if(this.opts.xRangeSource)this.externalRange=range;
      this.plot.setScale("x",{min:range[0],max:range[1]});
    }
  }

  private mountPlot(): void {
    this.plot?.destroy();
    this.refreshStats();
    const width = Math.max(240, Math.floor(this.hostEl.clientWidth || 560));
    const height = this.opts.height ?? 220;
    const uSeries: uPlot.Series[] = [{ label: this.opts.xLabel }];

    this.opts.series.forEach((s, idx) => {
      const color = s.color ?? PYDAQ_INK[idx % PYDAQ_INK.length];
      uSeries.push({
        label: s.label,
        stroke: color,
        fill: s.points ? color : undefined,
        width: this.opts.scatter ? 0 : (s.strokeWidth ?? 2.3),
        dash: s.dash,
        scale: "y",
        show: this.visible[idx] ?? true,
        spanGaps: false,
        paths: s.preciseGaps ? (u,i,first,last)=>{
          const stroke=new Path2D();
          let connected=false;
          for(let n=first;n<=last;n++) {
            const y=u.data[i][n];
            if(y==null){connected=false;continue;}
            const xPos=u.valToPos(u.data[0][n],"x",true),yPos=u.valToPos(y,"y",true);
            if(connected)stroke.lineTo(xPos,yPos);else stroke.moveTo(xPos,yPos);
            connected=true;
          }
          return {stroke};
        } : s.stepMode && steppedRightPath ? steppedRightPath : undefined,
        points: {
          show: Boolean(this.opts.scatter || s.points),
          size: s.pointShape ? 8 : this.opts.scatter ? 7 : 4,
          ...(s.pointShape==="square" ? {paths:(u:uPlot,i:number,lo:number,hi:number)=>{
            const fill=new Path2D(), clip=new Path2D(), radius=4*(window.devicePixelRatio||1);
            const {left,top,width,height}=u.bbox;
            clip.rect(left-radius,top-radius,width+2*radius,height+2*radius);
            for(let n=lo;n<=hi;n++) {
              const y=u.data[i][n];
              if(y==null)continue;
              fill.rect(u.valToPos(u.data[0][n],"x",true)-radius,
                u.valToPos(y,"y",true)-radius,2*radius,2*radius);
            }
            return {fill,stroke:null,clip,flags:3};
          }}:{}),
          stroke: color,
          fill: color,
        },
      });
    });

    const axes: uPlot.Axis[] = [
      {
        label: this.opts.hideXLabel ? undefined : this.opts.xLabel,
        stroke: "#243E56",
        grid: { stroke: "#BFCDD7", width: 1 },
        ticks: { stroke: "#94A8B9", width: 1 },
        ...(this.opts.hideXValues ? { values: () => [], size: 12 } : {}),
        labelSize: this.opts.hideXLabel ? 0 : 22,
      },
      {
        label: this.opts.yLabel,
        scale: "y",
        size: 62,
        stroke: "#243E56",
        grid: { stroke: "#BFCDD7", width: 1 },
        ticks: { stroke: "#94A8B9", width: 1 },
      },
    ];

    // Use a decimal point on every plot, including previews and filter spectra.
    for (const axis of axes) {
      axis.values ??= (_u, ticks) => ticks.map(value => value == null ? "" : String(value));
    }
    const desktop = this.opts.desktopAxes;
    if(desktop) {
      axes[0].splits=(u,_i,lo,hi)=>desktopTicks(lo,hi,u.width-90,false);
      axes[1].splits=(u,_i,lo,hi)=>desktopTicks(lo,hi,u.height-45,true);
      axes[1].size=42;
      axes[0].grid={show:false}; axes[1].grid={show:false};
      axes[0].size=this.opts.hideXValues?8:23;
      if(!this.opts.xLabel) axes[0].labelSize=0;
    }
    if(this.opts.releaseGrid) {
      axes[0].size=31; axes[0].gap=3; axes[0].ticks={...axes[0].ticks,size:5};
      axes[1].size=37;
      axes.slice(0,2).forEach((axis,index)=>{
        axis.grid={show:false}; axis.labelFont="13px sans-serif"; axis.font="12px sans-serif";
        axis.splits=(u,_i,lo,hi)=>{
          const px=index?u.height-55:u.width-90;
          const {major,minor}=releaseTicks(lo,hi,px,Boolean(index));
          const occupied=[...major,...minor].reduce((n,v)=>n+(index?12:u.ctx.measureText(String(v)).width+2),0);
          const fraction=major.length>=6?.2:major.length>=4?.4:major.length>=2?.6:.8;
          return occupied<px*fraction?[...major,...minor].sort((a,b)=>a-b):major;
        };
      });
    }
    const insets=this.opts.axisInsets;
    if(insets) {
      axes[0].labelSize=this.opts.hideXLabel?0:22;
      axes[0].size=insets.bottom-Number(axes[0].labelSize);
      axes[1].labelSize=24;
      axes[1].size=insets.left-24;
      for(const axis of axes) {
        axis.ticks={show:false};
        axis.labelFont="13px Noto Sans, sans-serif";
        axis.font="12px Noto Sans, sans-serif";
      }
    }
    if(this.opts.desktopTickLabels) axes[0].values=(_u,values)=>{
      const spacing=values.length>1 ? Math.min(...values.slice(1).map((v,i)=>Math.abs(v-values[i]))) : 1;
      const decimals=Math.max(0,Math.min(20,Math.ceil(-Math.log10(spacing)-1e-9)));
      return values.map(v=>Math.abs(v)<.001||Math.abs(v)>=10000?String(v):v.toFixed(decimals));
    };
    if(this.opts.readableYTicks) {
      // AxisItem labels a subdivision only when individual labels fit. Grid
      // subdivisions stay visible even when the labels would clip or overlap.
      axes[1].splits=(u,_i,lo,hi)=>{
        const px=insets?u.height-insets.top-insets.bottom:u.height-55;
        const {major,minor}=releaseTicks(lo,hi,px,true);
        const all=[...major,...minor].sort((a,b)=>a-b);
        const spacing=all.length>1?Math.min(...all.slice(1).map((v,i)=>v-all[i]))*px/(hi-lo):Infinity;
        return spacing>=17?all:major;
      };
      axes[1].values=(u,values)=>{
        const edge=7*(window.devicePixelRatio||1);
        return values.map(value=>{
          const y=u.valToPos(value,"y",true)-u.bbox.top;
          return y>=edge&&y<=u.bbox.height-edge?String(value):"";
        });
      };
    }
    const scales: uPlot.Scales = {
      x: { time: false, ...(this.opts.releaseGrid?{range:(u:uPlot,lo:number,hi:number)=>
          lo===this.firstTime&&hi===this.opts.x[this.opts.x.length-1]?desktopRange(lo,hi,insets?u.width-insets.left-insets.right:u.width-90):[lo,hi]}:{}) },
      y: this.opts.yRange ? { auto: false, range: this.opts.yRange } : {
        auto:true, ...(desktop ? {range:(u:uPlot,lo:number,hi:number)=>desktopRange(lo,hi,insets?u.height-insets.top-insets.bottom:u.height-45)}:{})},
    };

    if (this.opts.showPwmAxis) {
      // Exact desktop _PWMAxis parity: right-side axis coupled directly to voltage y-scale (0-5 V -> 0-255)
      axes.push({
        side: 1,
        scale: "y",
        size: insets?41:56,
        ...(insets?{labelSize:24}:{}),
        ...(this.opts.releaseGrid?{
          labelFont:"13px sans-serif",font:"12px sans-serif",
          splits:(u:uPlot,_i:number,lo:number,hi:number)=>{
            const wanted=(hi-lo)*51*24/Math.max(1,u.height-55);
            const spacing=[1,3,5,15,17,51,85].find(v=>v>=wanted)??255;
            const ticks:number[]=[];
            for(let code=0;code<=255;code+=spacing)if(code/51>=lo&&code/51<=hi)ticks.push(code/51);
            return ticks;
          },
        }:{}),
        label: this.opts.pwmLabel ?? "PWM (0–255)",
        stroke: "#243E56",
        grid: { show: false },
        ticks: { stroke: "#94A8B9", width: 1 },
        values: (_u, splits) =>
          splits.map((v) => {
            const code = Math.round(v * 51);
            return code >= 0 && code <= 255 ? String(code) : "";
          }),
      });
    }

    const hooks: uPlot.Hooks.Arrays = {
      drawAxes: [(u)=>{
        if (!desktop) return;
        const {left,top,width,height}=u.bbox;
        if(insets) {
          u.ctx.fillStyle="#bfcdd7";
          u.ctx.fillRect(left,top,1,height);
          u.ctx.fillRect(left,top+height-1,width,1);
        }
        for(const key of ["x","y"]){
          const scale=u.scales[key], horizontal=key==="x", px=horizontal?u.width-90:u.height-55;
          if(scale.min==null||scale.max==null)continue;
          const levels=releaseTicks(scale.min,scale.max,px,!horizontal);
          for(const [values,color] of [[levels.minor,"#d8e1e7"],[levels.major,"#bfcdd7"]] as const){
            u.ctx.fillStyle=color;
            for(const value of values){
              const pos=Math.round(u.valToPos(value,key,true)), thickness=Math.max(1,Math.round(window.devicePixelRatio||1));
              if(horizontal)u.ctx.fillRect(pos,top,thickness,height);else u.ctx.fillRect(left,pos,width,thickness);
            }
          }
        }
      }],
      drawClear: [
        (u) => {
          const ctx = u.ctx;
          ctx.save();
          ctx.fillStyle = "#F1F5F8";
          ctx.fillRect(u.bbox.left, u.bbox.top, u.bbox.width, u.bbox.height);
          for (const band of this.opts.bands ?? []) {
            const x0 = u.valToPos(band.startX, "x", true);
            const x1 = u.valToPos(band.endX, "x", true);
            const left = Math.max(u.bbox.left, Math.min(x0, x1));
            const right = Math.min(u.bbox.left + u.bbox.width, Math.max(x0, x1));
            if (right > left) {
              ctx.fillStyle = band.fill;
              ctx.fillRect(left, u.bbox.top, right - left, u.bbox.height);
            }
          }
          if (this.opts.shadedYBand) {
            const [lo, hi] = this.opts.shadedYBand;
            const y0 = u.valToPos(hi, "y", true);
            const y1 = u.valToPos(lo, "y", true);
            const top = Math.max(u.bbox.top, Math.min(y0, y1));
            const bot = Math.min(u.bbox.top + u.bbox.height, Math.max(y0, y1));
            if (bot > top) {
              ctx.fillStyle = "rgba(100, 149, 237, 0.294117647)";
              ctx.fillRect(u.bbox.left, top, u.bbox.width, bot - top);
              if (!insets) {
                ctx.strokeStyle = "rgba(65, 105, 225, 0.65)";
                ctx.lineWidth = 1;
                ctx.setLineDash([4, 3]);
                ctx.beginPath();
                ctx.moveTo(u.bbox.left, y0);
                ctx.lineTo(u.bbox.left + u.bbox.width, y0);
                ctx.moveTo(u.bbox.left, y1);
                ctx.lineTo(u.bbox.left + u.bbox.width, y1);
                ctx.stroke();
              }
            }
          }
          ctx.restore();
        },
      ],
      draw: [
        (u) => {
          const ctx = u.ctx;
          const vLines = this.opts.vLines ?? [];
          if (vLines.length) {
            ctx.save();
            for (const vl of vLines) {
              const px = u.valToPos(vl.x, "x", true);
              if (px < u.bbox.left || px > u.bbox.left + u.bbox.width) continue;
              ctx.strokeStyle = vl.color ?? "#243E56";
              ctx.lineWidth = vl.strokeWidth ?? 1.4;
              ctx.setLineDash(vl.dash ?? [5, 4]);
              ctx.beginPath();
              ctx.moveTo(px, u.bbox.top);
              ctx.lineTo(px, u.bbox.top + u.bbox.height);
              ctx.stroke();
              if (vl.label) {
                ctx.setLineDash([]);
                ctx.fillStyle = vl.color ?? "#243E56";
                ctx.font = vl.labelBefore ? "12px sans-serif" : "600 11px sans-serif";
                if(vl.labelBefore)ctx.textAlign="right";
                ctx.fillText(vl.label, px + (vl.labelBefore?-4:5), u.bbox.top + 14);
              }
            }
            ctx.restore();
          }
        },
      ],
      setScale: [
        (u, key) => {
          if (key === "x" && u === this.plot && this.opts.acquisitionEnvelope && this.opts.x.length > 1 &&
              !this.envelopeUpdating && !this.syncingX) {
            const {min,max} = u.scales.x;
            if (typeof min === "number" && typeof max === "number") {
              this.envelopeView = [min,max];
              this.queueEnvelopeDraw();
            }
          }
          if (key === "x" && !this.syncingX && this.opts.onZoomX) {
            const min = u.scales.x.min;
            const max = u.scales.x.max;
            if (typeof min === "number" && typeof max === "number") {
              const linked=this.externalRange;
              this.externalRange=undefined;
              if(linked&&Math.abs(min-linked[0])<1e-9&&Math.abs(max-linked[1])<1e-9)return;
              this.opts.onZoomX(min, max);
            }
          }
        },
      ],
      setCursor: [
        (u) => {
          if (!this.crosshairEl) return;
          if (!this.crosshairEnabled) {
            this.crosshairEl.textContent = "";
            return;
          }
          const idx = u.cursor.idx;
          if (idx == null || !u.data[0] || idx >= u.data[0].length) {
            this.crosshairEl.textContent = "";
            return;
          }
          const xVal = u.data[0][idx];
          const parts = [`x ${Number(xVal).toPrecision(4)}`];
          this.opts.series.forEach((s, sIdx) => {
            if (!this.visible[sIdx]) return;
            const yVal = u.data[sIdx + 1]?.[idx];
            if (typeof yVal === "number" && Number.isFinite(yVal)) {
              parts.push(`${s.label} ${yVal.toPrecision(7)}`);
            }
          });
          this.crosshairEl.textContent = parts.join("  ·  ");
        },
      ],
    };

    const config: uPlot.Options = {
      width,
      height,
      ...(insets ? {padding:[insets.top,insets.right,0,0] as [number,number,number,number]} :
        this.opts.releaseGrid?{padding:[8,this.opts.showPwmAxis?0:5,0,0] as [number,number,number,number]}:{}),
      series: uSeries,
      axes,
      scales,
      hooks,
      legend: { show: false },
      cursor: {
        drag: { x: true, y: false },
      },
    };
    this.hostEl.innerHTML = "";
    this.plot = new uPlot(config, this.buildDataArray(undefined, width), this.hostEl);
    const plot = this.plot;
    if (this.opts.onPoint) plot.over.addEventListener("click", event => {
      const box = plot.over.getBoundingClientRect();
      let distance = Infinity;
      let nearest = -1;
      this.opts.x.forEach((x, index) => {
        const y = this.opts.series[0].data[index];
        if (y == null) return;
        const d = Math.hypot(plot.valToPos(x, "x") + box.left - event.clientX,
          plot.valToPos(y, "y") + box.top - event.clientY);
        if (d < distance) {
          distance = d;
          nearest = index;
        }
      });
      if (nearest >= 0) this.opts.onPoint?.(nearest);
    });
  }

  public update(
    opts: Partial<Pick<PlotOptions, "x" | "series" | "bands" | "vLines" | "shadedYBand" | "yLabel" | "title" | "yRange">>,
  ): void {
    if (opts.x) this.opts.x = opts.x;
    if (opts.series) {
      this.opts.series = opts.series;
      this.visible = opts.series.map((_, i) => this.visible[i] ?? true);
      this.renderLegend();
    }
    if (opts.bands !== undefined) this.opts.bands = opts.bands;
    if (opts.vLines !== undefined) this.opts.vLines = opts.vLines;
    if (opts.shadedYBand !== undefined) this.opts.shadedYBand = opts.shadedYBand;
    if (opts.yLabel !== undefined) this.opts.yLabel = opts.yLabel;
    if (opts.title !== undefined) this.opts.title = opts.title;
    if (opts.yRange !== undefined) this.opts.yRange = opts.yRange;
    this.mountPlot();
    this.applyActiveXWindow();
  }

  public setSeriesData(x: number[], ys: (number | null)[][], bands?: PlotBand[], vLines?:PlotVLine[],
      clocks?: (number[] | undefined)[]): void {
    if(vLines)this.opts.vLines=vLines;
    if (bands) this.opts.bands = bands;
    this.opts.x = x;
    ys.forEach((arr, idx) => {
      const series = this.opts.series[idx];
      if (series) {
        series.data = arr;
        if (clocks) series.clock = clocks[idx];
      }
    });
    if (this.statusEl && this.statsTimer === undefined) {
      this.statsTimer = window.setTimeout(() => this.refreshStats(), 125);
    }
    if (this.opts.acquisitionEnvelope) {
      this.queueEnvelopeDraw();
    } else if (this.plot) {
      this.plot.setData(this.buildDataArray());
      this.applyActiveXWindow();
    } else {
      this.mountPlot();
    }
  }

  public resetView(): void {
    this.refreshStats();
    this.windowSpanSec = null;
    if (this.opts.acquisitionEnvelope) {
      this.envelopeView = undefined;
      this.queueEnvelopeDraw();
      return;
    }
    if (!this.plot) return;
    const xArr = this.opts.x;
    if (xArr.length >= 2) {
      const [min,max] = this.opts.desktopAxes ? desktopRange(this.firstTime,xArr[xArr.length-1],this.opts.axisInsets ? this.plot.width-this.opts.axisInsets.left-this.opts.axisInsets.right : this.plot.width-90)
        : [Math.min(this.firstTime,...xArr),Math.max(...xArr)];
      this.plot.setScale("x", {min,max});
    }
    if (!this.opts.yRange) {
      this.plot.redraw();
    }
  }

  public destroy(): void {
    window.cancelAnimationFrame(this.envelopeFrame);
    this.envelopeFrame = 0;
    window.clearTimeout(this.statsTimer);
    this.resizeObs?.disconnect();
    this.plot?.destroy();
    this.plot = null;
  }
}

/* ============================================================================
   PydaqMultiPlot: Authentic stacked X-linked RealtimePlotWindow container
   with one shared toolbar (Reset view, Full/Last 10s/30s, Crosshair, dB,
   Save PNG…) and one shared bottom status bar (Samples · Period · Gaps)
   ============================================================================ */
export interface MultiPlotOptions {
  title?: string;
  live?: boolean;
  linkX?: boolean;
  linkXByPixel?: boolean;
  showDbToggle?: boolean;
  onDbToggle?: (useDb: boolean) => void;
  statusText?: string;
  hideToolbar?: boolean;
  panels: PlotOptions[];
  gridLayout?: "stack" | "results";
}

export class PydaqMultiPlot {
  public readonly element: HTMLDivElement;
  public readonly panels: PydaqPlotCanvas[] = [];
  private statusEl: HTMLDivElement | null = null;
  private crosshairEl: HTMLSpanElement | null = null;
  private dbBtn: HTMLButtonElement | null = null;
  private titleEl: HTMLSpanElement | null = null;
  private opts: MultiPlotOptions;

  constructor(opts: MultiPlotOptions) {
    this.opts = opts;
    this.element = document.createElement("div");
    this.element.className = "pydaq-multiplot";

    if (!opts.hideToolbar) {
      const toolbar = document.createElement("div");
      toolbar.className = "pydaq-multiplot-toolbar";
      const liveBtns = opts.live
        ? `
          <div class="pydaq-plot-win-group" role="group" aria-label="Time window">
            <button type="button" class="btn-mini" data-mp-win="full" aria-pressed="true">Full</button>
            <button type="button" class="btn-mini" data-mp-win="10" aria-pressed="false">Last 10 s</button>
            <button type="button" class="btn-mini" data-mp-win="30" aria-pressed="false">Last 30 s</button>
          </div>
        `
        : "";
      const dbHtml = opts.showDbToggle
        ? `<button type="button" class="btn-mini" data-mp-db aria-pressed="false">dB</button>`
        : "";
      toolbar.innerHTML = `
        <div class="pydaq-plot-actions">
          <button type="button" class="btn-mini" data-mp-reset>Reset view</button>
          ${liveBtns}
          <button type="button" class="btn-mini" data-mp-crosshair aria-pressed="false">Crosshair</button>
          ${dbHtml}
          <button type="button" class="btn-mini" data-mp-png>Save PNG…</button>
        </div>
        ${opts.title ? `<span class="pydaq-plot-title" data-mp-title>${escapeHtml(opts.title)}</span>` : ""}
        <span class="pydaq-plot-crosshair" data-mp-crosshair-out aria-live="polite"></span>
      `;
      this.crosshairEl = toolbar.querySelector("[data-mp-crosshair-out]");
      this.dbBtn = toolbar.querySelector("[data-mp-db]");
      this.titleEl = toolbar.querySelector("[data-mp-title]");
      this.element.appendChild(toolbar);

      toolbar.querySelector("[data-mp-reset]")!.addEventListener("click", () => {
        this.panels.forEach((p) => p.resetView());
        toolbar.querySelectorAll<HTMLButtonElement>("[data-mp-win]").forEach((b) =>
          b.setAttribute("aria-pressed", String(b.getAttribute("data-mp-win") === "full")),
        );
      });

      let chOn = false;
      const chBtn = toolbar.querySelector<HTMLButtonElement>("[data-mp-crosshair]")!;
      chBtn.addEventListener("click", () => {
        chOn = !chOn;
        chBtn.setAttribute("aria-pressed", String(chOn));
        this.panels.forEach((p) => p.setCrosshairEnabled(chOn));
        if (!chOn && this.crosshairEl) this.crosshairEl.textContent = "";
      });

      toolbar.querySelectorAll<HTMLButtonElement>("[data-mp-win]").forEach((btn) => {
        btn.addEventListener("click", () => {
          const raw = btn.getAttribute("data-mp-win");
          const span = raw === "full" ? null : Number(raw);
          this.panels.forEach((p) => p.setTimeWindow(span));
          toolbar.querySelectorAll<HTMLButtonElement>("[data-mp-win]").forEach((b) =>
            b.setAttribute("aria-pressed", String(b === btn)),
          );
        });
      });

      if (this.dbBtn && opts.onDbToggle) {
        let useDb = false;
        this.dbBtn.addEventListener("click", () => {
          useDb = !useDb;
          this.dbBtn!.setAttribute("aria-pressed", String(useDb));
          opts.onDbToggle!(useDb);
        });
      }

      toolbar.querySelector("[data-mp-png]")!.addEventListener("click", () => this.exportCompositePng());
    }

    const body = document.createElement("div");
    body.className = opts.gridLayout === "results" ? "pydaq-results-plot-grid" : "pydaq-multiplot-stack";

    const linkX = opts.linkX ?? true;
    opts.panels.forEach((pOpts, idx) => {
      const panel = new PydaqPlotCanvas({
        ...pOpts,
        hideToolbar: true,
        xRangeSource:opts.linkXByPixel&&idx>0?this.panels[0]:undefined,
        onZoomX: linkX
          ? (min, max) => {
              this.panels.forEach((other, oIdx) => {
                if (oIdx !== idx) other.setExternalXScale(min, max, opts.linkXByPixel ? this.panels[idx] : undefined);
              });
            }
          : undefined,
      });
      if (opts.gridLayout === "results" && idx === 0) {
        panel.element.classList.add("pydaq-results-top-span");
      }
      this.panels.push(panel);
      body.appendChild(panel.element);
    });
    this.element.appendChild(body);

    if (opts.live || opts.statusText) {
      this.statusEl = document.createElement("div");
      this.statusEl.className = "pydaq-plot-statusbar";
      this.statusEl.setAttribute("data-plot-statusbar", "true");
      this.statusEl.textContent = opts.statusText ?? "Samples 0";
      this.element.appendChild(this.statusEl);
    }
  }

  public setTitle(title: string): void {
    if (this.titleEl) this.titleEl.textContent = title;
  }

  public setStatus(text: string): void {
    if (this.statusEl) this.statusEl.textContent = text;
  }

  public exportCompositePng(): void {
    const canvases = this.panels.map((p) => p.getCanvas()).filter((c): c is HTMLCanvasElement => Boolean(c));
    if (!canvases.length) return;
    const width = Math.max(...canvases.map((c) => c.width));
    const totalHeight = canvases.reduce((acc, c) => acc + c.height + 8, 8);
    const merged = document.createElement("canvas");
    merged.width = width;
    merged.height = totalHeight;
    const ctx = merged.getContext("2d");
    if (!ctx) return;
    ctx.fillStyle = "#F1F5F8";
    ctx.fillRect(0, 0, width, totalHeight);
    let y = 4;
    for (const c of canvases) {
      ctx.drawImage(c, 0, y);
      y += c.height + 8;
    }
    const base = (this.opts.title ?? "pydaq_plot").toLowerCase().replace(/[^a-z0-9]+/g, "_");
    downloadDataUrl(`${base}.png`, merged.toDataURL("image/png"));
  }

  public destroy(): void {
    this.panels.forEach((p) => p.destroy());
  }
}

/* ============================================================================
   PydaqParetoScatter: Interactive desktop-parity ParetoPlot with distinct
   shapes (star/triangle/square/diamond/circle), Pareto front vs dominated
   coloring, orange #B16A00 selection ring, and click-to-select points!
   ============================================================================ */
export interface ParetoScatterPoint {
  x: number;
  y: number;
  label: string;
  isPareto: boolean;
  shape: "star" | "triangle" | "square" | "diamond" | "circle";
}

export class PydaqParetoScatter {
  public readonly element: HTMLDivElement;
  private canvas: HTMLCanvasElement;
  private points: ParetoScatterPoint[] = [];
  private selectedIndex = 0;
  private xLabel: string;
  private yLabel: string;
  private onSelect?: (idx: number) => void;
  private screenPts: Array<{ px: number; py: number; idx: number }> = [];
  private resizeObs: ResizeObserver | null = null;
  private height: number;

  constructor(opts: {
    xLabel: string;
    yLabel: string;
    points: ParetoScatterPoint[];
    selectedIndex?: number;
    height?: number;
    onSelect?: (idx: number) => void;
  }) {
    this.xLabel = opts.xLabel;
    this.yLabel = opts.yLabel;
    this.points = opts.points;
    this.selectedIndex = opts.selectedIndex ?? 0;
    this.height = opts.height ?? 240;
    this.onSelect = opts.onSelect;

    this.element = document.createElement("div");
    this.element.className = "pydaq-plot-panel";
    this.element.innerHTML = `
      <div class="pydaq-plot-legend" style="font-size:11.5px;color:var(--ink-muted)">
        <span><strong style="color:#007574">●</strong> Pareto front</span>
        <span><strong style="color:#899BAA">●</strong> Dominated</span>
        <span><strong style="color:#007574">▲</strong> Best dynamic</span>
        <span><strong style="color:#007574">■</strong> Best static</span>
        <span><strong style="color:#214788">◆</strong> FROLS/AIC ref</span>
        <span><strong style="color:#B16A00">◯</strong> Selected</span>
      </div>
    `;
    this.canvas = document.createElement("canvas");
    this.canvas.style.width = "100%";
    this.canvas.style.height = `${this.height}px`;
    this.canvas.style.cursor = "pointer";
    this.canvas.style.display = "block";
    this.element.appendChild(this.canvas);

    this.canvas.addEventListener("click", (evt) => {
      const rect = this.canvas.getBoundingClientRect();
      const mx = evt.clientX - rect.left;
      const my = evt.clientY - rect.top;
      let bestIdx = -1;
      let bestDist = 20;
      for (const sp of this.screenPts) {
        const d = Math.hypot(sp.px - mx, sp.py - my);
        if (d < bestDist) {
          bestDist = d;
          bestIdx = sp.idx;
        }
      }
      if (bestIdx >= 0) {
        this.selectedIndex = bestIdx;
        this.draw();
        this.onSelect?.(bestIdx);
      }
    });

    this.resizeObs = new ResizeObserver(() => this.draw());
    this.resizeObs.observe(this.element);
    requestAnimationFrame(() => this.draw());
  }

  public setData(opts: {
    xLabel?: string;
    yLabel?: string;
    points?: ParetoScatterPoint[];
    selectedIndex?: number;
  }): void {
    if (opts.xLabel !== undefined) this.xLabel = opts.xLabel;
    if (opts.yLabel !== undefined) this.yLabel = opts.yLabel;
    if (opts.points !== undefined) this.points = opts.points;
    if (opts.selectedIndex !== undefined) this.selectedIndex = opts.selectedIndex;
    this.draw();
  }

  private drawShape(
    ctx: CanvasRenderingContext2D,
    shape: ParetoScatterPoint["shape"],
    x: number,
    y: number,
    r: number,
  ): void {
    ctx.beginPath();
    if (shape === "circle") {
      ctx.arc(x, y, r, 0, Math.PI * 2);
    } else if (shape === "square") {
      ctx.rect(x - r, y - r, r * 2, r * 2);
    } else if (shape === "triangle") {
      ctx.moveTo(x, y - r - 1);
      ctx.lineTo(x + r + 1, y + r);
      ctx.lineTo(x - r - 1, y + r);
      ctx.closePath();
    } else if (shape === "diamond") {
      ctx.moveTo(x, y - r - 1);
      ctx.lineTo(x + r + 1, y);
      ctx.lineTo(x, y + r + 1);
      ctx.lineTo(x - r - 1, y);
      ctx.closePath();
    } else {
      // star
      for (let i = 0; i < 10; i++) {
        const rad = i % 2 === 0 ? r + 2 : r * 0.45;
        const ang = (Math.PI / 5) * i - Math.PI / 2;
        const sx = x + Math.cos(ang) * rad;
        const sy = y + Math.sin(ang) * rad;
        if (i === 0) ctx.moveTo(sx, sy);
        else ctx.lineTo(sx, sy);
      }
      ctx.closePath();
    }
    ctx.fill();
    ctx.stroke();
  }

  public draw(): void {
    const cssW = Math.max(260, Math.floor(this.element.clientWidth || 440));
    const cssH = this.height;
    const dpr = window.devicePixelRatio || 1;
    this.canvas.width = Math.round(cssW * dpr);
    this.canvas.height = Math.round(cssH * dpr);
    const ctx = this.canvas.getContext("2d");
    if (!ctx) return;
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);

    ctx.fillStyle = "#F1F5F8";
    ctx.fillRect(0, 0, cssW, cssH);

    const pad = { l: 78, r: 12, t: 33, b: 46 };
    const pw = Math.max(40, cssW - pad.l - pad.r);
    const ph = Math.max(40, cssH - pad.t - pad.b);

    const xs = this.points.map((p) => p.x).filter(Number.isFinite);
    const ys = this.points.map((p) => p.y).filter(Number.isFinite);
    let xMin = xs.length ? Math.min(...xs) : 0;
    let xMax = xs.length ? Math.max(...xs) : 1;
    let yMin = ys.length ? Math.min(...ys) : 0;
    let yMax = ys.length ? Math.max(...ys) : 1;
    if (Math.abs(xMax - xMin) < 1e-9) {
      xMin -= 0.05;
      xMax += 0.05;
    }
    if (Math.abs(yMax - yMin) < 1e-9) {
      yMin -= 0.05;
      yMax += 0.05;
    }
    // The selected Qt scatter symbol includes a ten-pixel radius in auto-range.
    const dx=(xMax-xMin)*10/Math.max(1,pw-20),dy=(yMax-yMin)*10/Math.max(1,ph-20);
    [xMin,xMax]=desktopRange(xMin-dx,xMax+dx,pw);
    [yMin,yMax]=desktopRange(yMin-dy,yMax+dy,ph);
    ctx.font="12px sans-serif";
    const ticks=(lo:number,hi:number,horizontal:boolean)=>{
      const size=horizontal?pw:ph,levels=releaseTicks(lo,hi,size,!horizontal);
      const fill=[...levels.major,...levels.minor].reduce((n,v)=>n+(horizontal?ctx.measureText(String(v)).width+2:12),0)/size;
      const limit=levels.major.length>=6?.2:levels.major.length>=4?.4:levels.major.length>=2?.6:.8;
      for(const [values,color,labels] of [[levels.minor,"#d8e1e7",fill<limit],[levels.major,"#bfcdd7",true]] as const){
        for(const v of values){
          const f=(v-lo)/(hi-lo),pos=Math.round(horizontal?pad.l+f*pw:pad.t+(1-f)*ph);
          ctx.fillStyle=color;
          if(horizontal)ctx.fillRect(pos,pad.t,1,ph);else ctx.fillRect(pad.l,pos,pw,1);
          if(labels){ctx.fillStyle="#243e56";ctx.textAlign=horizontal?"center":"right";
            ctx.fillText(String(v),horizontal?pos:pad.l-6,horizontal?pad.t+ph+14:pos+4);}
        }
      }
    };
    ticks(xMin,xMax,true);ticks(yMin,yMax,false);

    // Axis labels
    ctx.fillStyle = "#243E56";
    ctx.font = "13px sans-serif";
    ctx.textAlign = "center";
    ctx.fillText(this.xLabel, pad.l + pw / 2, cssH - 6);
    ctx.save();
    ctx.translate(14, pad.t + ph / 2);
    ctx.rotate(-Math.PI / 2);
    ctx.fillText(this.yLabel, 0, 0);
    ctx.restore();

    // Points
    this.screenPts = [];
    this.points.forEach((pt, idx) => {
      const px = pad.l + ((pt.x - xMin) / (xMax - xMin)) * pw;
      const py = pad.t + ph - ((pt.y - yMin) / (yMax - yMin)) * ph;
      this.screenPts.push({ px, py, idx });

      const color = pt.isPareto ? "#007574" : "#899BAA";
      ctx.fillStyle = color;
      ctx.strokeStyle = "#FFFFFF";
      ctx.lineWidth = 1.2;
      this.drawShape(ctx, pt.shape, px, py, ["star","square","triangle"].includes(pt.shape) ? 8 : 6);

      if (idx === this.selectedIndex) {
        ctx.beginPath();
        ctx.arc(px, py, 9.5, 0, Math.PI * 2);
        ctx.strokeStyle = "#B16A00";
        ctx.lineWidth = 2.4;
        ctx.stroke();
      }
    });
  }

  public destroy(): void {
    this.resizeObs?.disconnect();
  }
}
