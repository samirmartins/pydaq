import { numericValue } from "../utils/decimal";
import { liveParetoPanel } from "./live_pareto_panel";
import { clockStepProbe } from "./prbs_design";
import { sampleClock } from "../utils/stream_plot";
import { configurePareto, paretoSetup, reuseMeasuredBranch } from "./pareto_setup";
import { openPydaqDialog } from "../components/modal";
import { PydaqPlotCanvas, PydaqMultiPlot, PydaqParetoScatter, type ParetoScatterPoint } from "../components/plot_canvas";
import { downloadText, downloadBase64, downloadZip } from "../utils/download";
import { escapeHtml, renderLatex } from "../utils/math";
import type { ViewContext } from "./context";
import { openResultsDialog, openOfflineSearchDialog, registerPhase7Handlers, identificationArgs, confirmedSweepSettling, openModelSettingsDialog } from "./ops_ident";

function openLiveIdentificationModal(ctx: ViewContext, session:ReturnType<typeof identificationArgs>, note:string, multiobjective:boolean): void {
  let chart: PydaqMultiPlot | undefined;
  let lastLive: any = null;
  let latestRecording: any;
  let panel: ReturnType<typeof liveParetoPanel> | undefined;
  let published:any;
  const body = document.createElement("div");
  body.setAttribute("data-live-modal", "true");
  body.innerHTML = `
    <div class="live-controls">
      <div class="pydaq-field">
        <label for="live-win">Fit data</label>
        <select id="live-win" class="pydaq-select" data-live-window-mode>
          <option value="from_start">From the start</option>
          <option value="last_n">Last X samples</option>
        </select>
      </div>
      <div class="pydaq-field">
        <label for="live-size">X</label>
        <input id="live-size" class="pydaq-input" data-live-window-size type="number" min="10" max="2000000000" value="200" disabled />
      </div>
      <label class="pydaq-field">Validation (%)<input class="pydaq-input" data-live-validation type="number" min="1" max="99"
        value="${Math.round(100 * (1 - identificationArgs().train_ratio))}"></label>
      <label class="pydaq-field">Fit interval (s)<input class="pydaq-input" data-live-cadence type="text" inputmode="decimal" min=".5" max="120" step=".1" value="2"></label>
      <button type="button" class="pydaq-btn" data-live-settings>Model settings…</button>
    </div>
    <p data-live-prbs-note></p>
    <div hidden>
      <input data-live-ts value="${session.ts}" disabled>
      <input data-live-dur value="${session.session_duration}" disabled>
      ${[["degree", "degree"],["out-lag","out_lag"],["inp-lag","inp_lag"]].map(([id,key])=>
        `<input type="number" data-live-${id} value="${session[key as "degree"|"out_lag"|"inp_lag"]}">`).join("")}
    </div>
    <div data-live-panels style="display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,480px),1fr));gap:12px">
      <div data-live-output style="min-width:0"></div>
      <div data-live-pareto-host hidden style="min-width:0">
        <button class="pydaq-btn" data-live-close-pareto>Hide Pareto</button>
      </div>
    </div>
    <div class="live-bottom"><span data-live-bottom-status>Acquiring…</span>
      <details data-live-tools><summary>More</summary><div class="live-tools-panel">    <div data-live-extensions>
      <button type="button" class="pydaq-btn" data-live-export disabled>Export recording…</button>
      <button type="button" class="pydaq-btn" data-live-open-pareto disabled>Live Pareto…</button>
    </div>
<div data-live-history></div></div></details>
      <button type="button" class="pydaq-btn" data-live-stop>Stop</button>
      <button type="button" class="pydaq-btn" data-live-keep disabled>Stop and keep model</button>
    </div>
  `;
  body.querySelector("[data-live-prbs-note]")!.textContent=note;
  const scope = body.querySelector<HTMLSelectElement>("[data-live-window-mode]")!;
  const stop = body.querySelector<HTMLButtonElement>("[data-live-stop]")!;
  const validation = body.querySelector<HTMLInputElement>("[data-live-validation]")!;
  scope.onchange = () => {
    body.querySelector<HTMLInputElement>("[data-live-window-size]")!.disabled = scope.value !== "last_n";
  };
  const running = (active: boolean) => {
    body.querySelectorAll<HTMLInputElement>("[data-live-ts], [data-live-dur]").forEach(el => el.disabled = active);
  };
  body.querySelector<HTMLButtonElement>("[data-live-settings]")!.onclick = () => {
    openModelSettingsDialog(ctx, () => {
      const settings = identificationArgs();
      validation.value = String(Math.round(100 * (1 - settings.train_ratio)));
      for (const key of ["degree", "inp_lag", "out_lag"] as const) {
        body.querySelector<HTMLInputElement>(`[data-live-${key.replace("_", "-")}]`)!.value = String(settings[key]);
      }
    });
  };
  const exportBtn = body.querySelector<HTMLButtonElement>("[data-live-export]")!;
  const saveOnStop=ctx.state.saveData;
  let generation = 0, failed = false, failure: string|undefined;
  let decision: "stop" | "keep" | undefined;
  let liveClock: AbortController | undefined, workerSession:number|undefined;
  exportBtn.onclick = async () => {
    if(workerSession===undefined)return;
    try {
      const files=await ctx.runtime.engineCall<Record<string,string>>("live_export",{session:workerSession,error:failure});
      if(Object.keys(files).length)await downloadZip("system_identification",files);
    } catch(error){ctx.setFooterStatus(String(error),"alert");}
  };
  const stopLiveTimer = async (save=false) => {
    generation++;
    liveClock?.abort();
    const current=workerSession;
    workerSession=undefined;
    if(current===undefined)return;
    try{
      const result=await ctx.runtime.engineCall<{artifacts?:Record<string,string>}>("live_stop",{session:current,save,error:failure});
      if(result.artifacts){
        ctx.state.artifacts=result.artifacts;
        await downloadZip("system_identification",result.artifacts);
      }
    }catch(error){if(save)ctx.setFooterStatus(String(error),"alert");}
  };

  const { close, dialog } = openPydaqDialog({
    breadcrumb: ["PYDAQ", "System Identification", "Live identification"],
    body,
    width: "900px", height: "650px",
    beforeClose: async () => {
      // Rejecting the native live window (Escape/title-bar close) retains its
      // displayed model. Only its explicit Stop button discards the model.
      if (decision !== "stop" && lastLive?.kept_model && (!panel || published) && !await retainModel())return false;
      await stopLiveTimer(saveOnStop);
      return true;
    },
    onClose: () => {
      chart?.destroy(); panel?.destroy();
      if (decision !== "stop" || failed || !(latestRecording?.time.length > 3)) return;
      const recorded = latestRecording;
      const question = multiobjective ? "Build the complete Pareto front?" : "Select a model offline?";
      openPydaqDialog({breadcrumb:["Live acquisition stopped"],body:question,width:"400px",
        actions:[{label:"No",primary:true,onClick:done=>done()},
          {label:"Yes",onClick:done=>{
            done();
            // Native post-live analysis starts at the next excitation block.
            const block=recorded.excitation_metadata?.block_samples;
            const first=Math.round(recorded.time[0]/recorded.ts);
            const offset=block ? (block - first % block) % block : 0;
            const followup={...recorded,offset:Math.max(0,first-Number(ctx.state.boardFamily==="arduino"))+offset};
            for(const key of ["time","u","y","requested"])
              if(Array.isArray(recorded[key]))followup[key]=recorded[key].slice(offset);
            if(!multiobjective){openOfflineSearchDialog(ctx,followup,{...session,...identificationArgs()});return;}
            const limits=followup.u.length?followup.u.reduce(([lo,hi]:number[],v:number)=>[Math.min(lo,v),Math.max(hi,v)],[Infinity,-Infinity]):undefined;
            configurePareto(ctx,session.input_channel,false,limits,()=>openParetoModal(ctx,followup));
          }}]});
    },
  });

  dialog.classList.add("live-release-window");
  stop.onclick=()=>{decision="stop";close();};
  const begin=async()=>{
    await stopLiveTimer();
    hidePareto();
    if(multiobjective)showPareto();
    chart?.destroy();
    chart = undefined;
    running(true);
    stop.disabled = false;
    const out = body.querySelector<HTMLElement>("[data-live-output]")!;
    out.innerHTML = `<p>Streaming identification windows…</p>`;
    try {
      const token = generation;
      lastLive = null; latestRecording = undefined; failed = false; failure=undefined;
      exportBtn.disabled = true;
      body.querySelector<HTMLButtonElement>("[data-live-open-pareto]")!.disabled = true;
      const keep = body.querySelector<HTMLButtonElement>("[data-live-keep]")!;
      keep.disabled = true;
      const ts = Number(body.querySelector<HTMLInputElement>("[data-live-ts]")!.value);
      if (ts < .002) throw Error("Choose a sample period of at least 2 ms.");
      const clock = liveClock = new AbortController();
      const header=await ctx.runtime.engineCall("live_start", {
        ...session, continuous:true, clocked:true, ts,
        session_duration:session.session_duration,
        update_every: 25,
      });
      if (token !== generation){void ctx.runtime.engineCall("live_stop",header).catch(()=>{});return;}
      workerSession=header.session;
      const origin=performance.now(); let ticks=0;
      out.innerHTML = `<div data-live-fit-summary>Waiting for samples</div><div data-live-equation><strong>Live model</strong> <span>Waiting for a model…</span></div><div data-live-stream-msg></div><div data-live-plot></div>
        <table class="data-table" data-live-table><thead><tr><th>#</th><th>Time</th><th>Window</th>
        <th>RRSE</th><th>Model</th></tr></thead><tbody></tbody></table>`;
      const tbody = out.querySelector("tbody")!;
      body.querySelector("[data-live-history]")!.replaceChildren(tbody.closest("table")!);
      const message = out.querySelector<HTMLElement>("[data-live-stream-msg]")!;
      const parameter = (key: string) => {
        const field = body.querySelector<HTMLInputElement>(`[data-live-${key}]`)!;
        return field.checkValidity() && field.value ? numericValue(field) : Number(field.defaultValue);
      };
      let previousRRSE:number|undefined, rrseTrend="", updatedAt="";
      const next = async () => {
        if (token !== generation) return;
        try {
          const batch=Math.max(1,Math.round(.15/ts));
          if(!await sampleClock([(ticks+(ticks ? batch-1 : 0))*ts],origin,clock.signal,()=>{}) || token!==generation)return;
          const due=1+Math.floor((performance.now()-origin)/(ts*1000));
          const result = await ctx.runtime.engineCall("live_next", {
            ...identificationArgs(),session:header.session,chunk:Math.max(1,Math.min(256,due-ticks)),
            update_every: Math.round(parameter("cadence") / ts),
            train_ratio: 1 - parameter("validation") / 100,
            degree: parameter("degree"), out_lag: parameter("out-lag"), inp_lag: parameter("inp-lag"),
            window_mode: body.querySelector<HTMLSelectElement>("[data-live-window-mode]")!.value,
            window_size: parameter("window-size"),
          });
          if (token !== generation) return;
          ticks+=result.ticks;
          if(result.warming){void next();return;}
          const { time, u, y } = result.recording;
          const snap = result.snapshot;
          latestRecording = result.recording;
          exportBtn.disabled=false;
          const validation=result.bands.find((b:any)=>b.phase==="validation");
          const bands=validation?[{startX:validation.start_t,endX:validation.end_t,fill:"rgba(37,117,193,.15)"}]:[];
          const lines=validation?[{x:validation.start_t,color:"#24598d",dash:[5,3],strokeWidth:1}]:[];
          const outputLines=validation?[
            {...lines[0],label:"Validation",strokeWidth:1.5,labelBefore:true},
            {x:validation.end_t,color:"#c8c864",dash:[],strokeWidth:1},
          ]:[];
          const fit = panel ? published?.model : result.kept_model ?? lastLive?.kept_model;
          const start = scope.value === "last_n" ? Math.max(0, time.length - parameter("window-size")) : 0;
          const x = time.slice(start);
          const prediction = new Array(x.length).fill(null);
          if (fit) {
            const offset = Math.round((fit.time_valid[0] - x[0]) / ts);
            fit.yhat_valid.forEach((v: number, i: number) => {
              if (offset + i >= 0 && offset + i < x.length) prediction[offset + i] = v;
            });
          }
          if (!chart) {
            chart = new PydaqMultiPlot({live:true, hideToolbar:true, linkX:true, linkXByPixel:true, panels:[
              {xLabel:"", yLabel:"Output (V)", x, height:Math.max(150,Math.min(300,window.innerHeight*.34)), desktopAxes:true,releaseGrid:true,desktopTickLabels:true,readableYTicks:true,hideXLabel:true,axisInsets:{left:65,top:8,right:0,bottom:24}, bands, vLines:outputLines,
                series: [{label: "Measured output", data: y.slice(start), color: "#005452"},
                  {label: "Free-run prediction", data: prediction, color: "#973909", dash: [5, 3]}]},
              {xLabel:"Experiment time (s)", yLabel:"Input (V)", x, height:Math.max(90,Math.min(145,window.innerHeight*.15)), desktopAxes:true,releaseGrid:true,desktopTickLabels:true,readableYTicks:true,axisInsets:{left:65,top:8,right:0,bottom:48},
                showPwmAxis:ctx.state.boardFamily==="arduino",vLines:lines,
                series: [{label: "Applied input", data: u.slice(start), color: "#005452", stepMode: true}]},
            ]});
            out.querySelector("[data-live-plot]")!.replaceChildren(chart.element);
          } else {
            chart.panels[0].setSeriesData(x, [y.slice(start), prediction], bands,outputLines);
            chart.panels[1].setSeriesData(x, [u.slice(start)],undefined,lines);
          }
          chart.setStatus(`${time.length} aligned samples · ${ts} s`);
          if (result.done) running(false);
          message.textContent = result.done ? "Live identification finished." :
            `${time.length} samples · ${(panel ? published : snap) ? "Model updated" : "Awaiting fit (amber)"}`;
          body.querySelector("[data-live-bottom-status]")!.textContent=fit?"Model updated.":"Waiting for usable samples.";
          if(!fit)out.querySelector("[data-live-fit-summary]")!.textContent=`${time.length} aligned samples · Waiting for a model`;
          if (snap) {
            tbody.insertAdjacentHTML("beforeend", `<tr data-out-lag="${result.kept_model.settings.out_lag}"><td>${tbody.rows.length+1}</td><td>${snap.end_time.toFixed(4)}</td>
              <td>${snap.start_index}..${snap.end_index}</td><td>${snap.rrse.toFixed(5)}</td>
              <td>${renderLatex(snap.equation_latex)}</td></tr>`);
            const equation=fit?.equation_texts?.slice(1).map((part:string)=>part.replace(/^\$|\$$/g,"")).join(" ");
            if(!panel)out.querySelector("[data-live-equation] span")!.innerHTML=renderLatex(equation||snap.equation_latex);
            rrseTrend=previousRRSE===undefined?"":snap.rrse<previousRRSE-1e-6?" (↓)":snap.rrse>previousRRSE+1e-6?" (↑)":" (=)";
            previousRRSE=snap.rrse;
            updatedAt=new Date().toLocaleTimeString("en-GB");
            lastLive = result;
            exportBtn.disabled = false;
            keep.disabled = !!panel && !published;
            body.querySelector<HTMLButtonElement>("[data-live-open-pareto]")!.disabled = !paretoSetup(ctx).curve;
            if(multiobjective && !panel)body.querySelector<HTMLButtonElement>("[data-live-open-pareto]")!.click();
            else await panel?.refresh(result);
          }
          // Pending samples are not scored validation data. The retained
          // fit has the exact native training/forecast counts and term count.
          if(!panel && lastLive?.kept_model&&lastLive.snapshot) {
            const model=lastLive.kept_model, published=lastLive.snapshot, summary=model.validation;
            out.querySelector("[data-live-fit-summary]")!.textContent=
              `${summary.model} · ${model.terms.length} terms · RRSE ${Number(published.rrse.toPrecision(4))}${rrseTrend}\n`+
              `${summary.training} training / ${summary.validation} validation · ${Math.max(0,time.length-published.end_index)} awaiting fit · Updated ${updatedAt}`;
          }
          if (chart) {
            const host = out.querySelector<HTMLElement>("[data-live-plot]")!;
            const rect = host.getBoundingClientRect();
            const plotsHeight = [...host.querySelectorAll(".uplot")].reduce((h, el) => h+el.getBoundingClientRect().height, 0);
            const bottom = body.querySelector(".live-bottom")!.getBoundingClientRect().top;
            const budget = Math.max(128, bottom-rect.top-(rect.height-plotsHeight)-3);
            const drawable=Math.max(64,budget-32-56);
            chart.panels[0].setHeight(32+.525*drawable);
            chart.panels[1].setHeight(56+.475*drawable);
          }
          if (!result.done && token === generation) void next();
        } catch (err) {
          if (token !== generation) return;
          failed = true;failure=String(err);
          message.textContent = failure;
          keep.disabled = true;
          lastLive = null;
          body.querySelector<HTMLButtonElement>("[data-live-open-pareto]")!.disabled = true;
          running(false);
        }
      };
      await next();
    } catch (err) {
      failed = true;
      running(false);
      out.textContent = String(err);
    }
  };

  async function retainModel():Promise<boolean> {
    if (!lastLive?.kept_model) return true;
    let model=lastLive.kept_model,recording=lastLive.recording;
    if(panel) {
      try {
        const kept=await panel.keep();
        if(!kept)throw Error("No live Pareto candidate is available to keep.");
        ({model,recording}=kept);
      } catch(error) {body.querySelector("[data-live-bottom-status]")!.textContent=String(error);return false;}
    }
    ctx.state.lastModel = { ...model, recording };
    ctx.state.modelHistory.push({
      id: ctx.state.modelHistory.length + 1,
      label: `#${ctx.state.modelHistory.length + 1} Live Kept`,
      metrics: model.metrics,
      equationLatex: model.equation_latex,
      timeValid: model.time_valid,
      yValid: model.y_valid,
      yhatValid: model.yhat_valid,
      settings: model.settings,
      syspyB64: model.syspy_b64,
    });
    ctx.setFooterStatus("Kept latest live identification model.");
    return true;
  }
  body.querySelector("[data-live-keep]")!.addEventListener("click",()=>{decision="keep";close();});

  const host = body.querySelector<HTMLElement>("[data-live-pareto-host]")!;
  function hidePareto() {
    panel?.destroy();
    panel = undefined;
    published = undefined;
    host.hidden = true;
    dialog.style.maxWidth = "900px";
    dialog.style.height = "650px";
  }
  body.querySelector("[data-live-close-pareto]")!.addEventListener("click", hidePareto);
  function showPareto() {
    if (panel) return;
    body.querySelector<HTMLDetailsElement>("[data-live-tools]")!.open=false;
    host.hidden = false;
    dialog.style.maxWidth = "1180px";
    dialog.style.height = "680px";
    panel = liveParetoPanel(ctx,host,(model,result,label)=>{
      published={model,result};
      body.querySelector<HTMLButtonElement>("[data-live-keep]")!.disabled=false;
      const equation=body.querySelector("[data-live-equation] span");
      if(equation)equation.innerHTML=renderLatex(model.equation_texts?.slice(1).map((v:string)=>v.replace(/^\$|\$$/g,"")).join(" ")||model.equation_latex);
      const summary=body.querySelector("[data-live-fit-summary]");
      if(summary)summary.textContent=label;
      body.querySelector("[data-live-bottom-status]")!.textContent="Live Pareto model updated.";
    });
    if(lastLive)void panel.refresh(lastLive);
  }
  body.querySelector("[data-live-open-pareto]")!.addEventListener("click",showPareto);
  void begin();
}

async function measureSweep(ctx: ViewContext, args: Record<string, unknown>, signal: AbortSignal,
    update: (step: any) => void, calibrating:(seconds:number)=>void) {
  let settling=args.confirmed_settling;
  if(args.auto_hold&&!settling){
    try{
      const proof=await clockStepProbe(ctx,{...args,ao_min:args.u_min,ao_max:args.u_max,calibration_only:true},
        signal,frame=>{if(frame.time?.length)calibrating(frame.time.at(-1));});
      settling=proof?.settling_s;
    }catch(error){
      if(!String(error).includes("Step did not settle"))throw error;
    }
  }
  if(signal.aborted)return;
  const header=await ctx.runtime.engineCall("static_start",{...args,clocked:true,confirmed_settling:settling,
    auto_hold:Boolean(args.auto_hold&&settling)});
  const {session,period,first}=header;
  const origin=performance.now();
  let count=0,done=false;
  try {
    while(!signal.aborted){
      const batch=count?Math.max(1,Math.round(.06/period)):1;
      if(!await sampleClock([first+(count+batch-1)*period],origin,signal,()=>{}))return;
      const due=1+Math.floor(((performance.now()-origin)/1000-first)/period);
      if(due<=count)continue;
      const step=await ctx.runtime.engineCall("static_next",{session,count:Math.min(256,due-count)});
      count=step.acquired;done=step.done;
      if(signal.aborted)return;
      update(step);
      if(done)return {result:step.result,period};
    }
  } finally {
    if(!done)await ctx.runtime.engineCall("static_cancel",{session}).catch(()=>{});
  }
}

function openStaticSweepModal(ctx: ViewContext, integrated?: (accepted:boolean) => void): void {
  let accepted = false;
  const setup = paretoSetup(ctx), session = identificationArgs();
  const saveSweep=ctx.state.saveData;
  const controller = new AbortController();
  let remember: (()=>void) | undefined;
  const arduino = ctx.state.boardFamily === "arduino";
  let plot: PydaqPlotCanvas | undefined;
  const body = document.createElement("div");
  body.dataset.sweepModal = "true";
  body.innerHTML = `
    <p data-sweep-output role="status">Preparing static sweep…</p>
    <div data-sweep-history></div>
    <div data-sweep-review hidden>
      <select class="pydaq-select" aria-label="Curve to reuse" data-sweep-branch></select>
      <details><summary>Measurement details</summary><span data-sweep-gap></span></details>
    </div>
    <button type="button" class="pydaq-btn" data-sweep-stop>Cancel static sweep</button>
    <button type="button" class="pydaq-btn" data-sweep-save hidden disabled>Save selected curve…</button>`;
  const out=body.querySelector<HTMLElement>("[data-sweep-output]")!;
  const chart=body.querySelector<HTMLElement>("[data-sweep-history]")!;
  const stop=body.querySelector<HTMLButtonElement>("[data-sweep-stop]")!;
  const save=body.querySelector<HTMLButtonElement>("[data-sweep-save]")!;
  const branch=body.querySelector<HTMLSelectElement>("[data-sweep-branch]")!;
  const {close,dialog}=openPydaqDialog({
    breadcrumb:["PYDAQ","Static operating points"], body, width:"700px", height:"425px",
    onClose:()=>{controller.abort();plot?.destroy();remember?.();integrated?.(accepted);},
  });
  dialog.classList.add("static-release-window");
  stop.onclick=close;
  const t:number[]=[], u:number[]=[], y:number[]=[];
  plot=new PydaqPlotCanvas({hideToolbar:true,desktopAxes:true,showPwmAxis:arduino,height:264,
    x:[], xLabel:"Time (s)", yLabel:"Voltage (V)",series:[
      {label:"Applied input", data:[], stepMode:"preceding"}, {label:"Measured output", data:[]},
    ]});
  chart.append(plot.element);
  void measureSweep(ctx,{
    u_min:setup.low,u_max:setup.high,points:setup.points,
    return_sweep:setup.return_sweep,tolerance:setup.tolerance,
    auto_hold:true,confirmed_settling:confirmedSweepSettling(ctx,setup.low,setup.high),
    settle_s:.8,max_hold:8,
    ts:session.ts,input_channel:session.input_channel,output_channel:session.output_channel,
  },controller.signal,step=>{
    out.dataset.sweepDirection=step.direction;
    out.textContent=`Waiting at ${Number(step.level.toPrecision(4))} V · ${step.points.length} of ${step.total} stable points.`;
    t.push(...step.trace.time);u.push(...step.trace.input);y.push(...step.trace.output);
    // Reserve both scans bordering each write so decimation cannot move a step.
    const budget = 1500 - 2 * (step.total - 1) - 1;
    const stride = t.length <= 1500 ? 1 : Math.ceil(t.length / budget);
    const display = (arr:number[]) => stride === 1 ? arr : arr.filter((_,i) =>
      i % stride === 0 || i === u.length - 1 || u[i] !== u[i-1] || u[i] !== u[i+1]);
    plot!.setSeriesData(display(t),[display(u),display(y)]);
  },seconds=>{out.textContent=`Measuring settling time · ${seconds.toFixed(3)} s…`;}).then(async completed=>{
    if(!completed || controller.signal.aborted)return;
    const {result:res,period}=completed;
    if(saveSweep){
      const files=await ctx.runtime.engineCall<Record<string,string>>("static_export",{
        sweep:res,period,time:t,input:u,output:y,
      });
      await downloadZip("static_sweep",files);
      if(controller.signal.aborted)return;
    }
    delete out.dataset.sweepDirection;
    ctx.state.lastStaticSweep=res;
    out.textContent=`${res.points.length} settled operating points${res.saturated_points ? " · "+res.saturated_points+" at converter limit" : ""} · Choose the curve to reuse.`;
    if (integrated) {
      reuseMeasuredBranch(ctx, setup.branch, res[setup.branch]);
      accepted = true;
      close();
      return;
    }
    const names=res.return_sweep?["ascending","descending"]:["ascending"];
    const label=(n:string)=>n[0].toUpperCase()+n.slice(1);
    branch.replaceChildren(...names.map(n=>new Option(label(n),n)));
    branch.value=names.includes(setup.branch)?setup.branch:"ascending";
    remember=()=>reuseMeasuredBranch(ctx,branch.value,res[branch.value]);
    plot?.destroy();chart.replaceChildren();chart.dataset.sweepPlot="true";
    const points=res.ascending.u, reverse=[...res.descending.y].reverse(), mid=Math.floor(points.length/2);
    plot=new PydaqPlotCanvas({x:points,xLabel:"Applied input (V)",yLabel:"Steady output (V)",scatter:true,
      hideToolbar:true,desktopAxes:true,releaseGrid:true,height:238,
      axisInsets:{left:73,top:10,right:9,bottom:48},
      series:names.map(n=>({label:label(n),data:n==="ascending"?res.ascending.y:reverse,pointShape:n==="ascending"?"circle":"square"}))});
    chart.append(plot.element);
    body.querySelector<HTMLElement>("[data-sweep-review]")!.hidden=false;
    body.querySelector<HTMLElement>("[data-sweep-gap]")!.textContent=String(reverse.length?Math.abs(reverse[mid]-res.ascending.y[mid]):0);
    stop.textContent="Close";save.hidden=save.disabled=false;
    save.onclick=()=>{
      const curve=res[branch.value];
      const rows=curve.u.map((v:number,i:number)=>`${v} ${curve.y[i]}`);
      downloadText(`static_curve_${branch.value}.dat`,rows.join("\n")+"\n","text/plain");
    };
  }).catch(error=>{
    if(controller.signal.aborted)return;
    out.textContent=String(error);stop.textContent="Close";
  });
}

function measuredStaticPoints(curve: {theory_check?: {points:number[][]}}) {
  const rows = curve.theory_check?.points;
  if (!rows?.length) return [];
  return [{label:"Independent measured points",data:rows.map(row=>row[1]),clock:rows.map(row=>row[0]),
    points:true,strokeWidth:0,pointShape:"circle" as const}];
}

function paretoDetailPlots(
  reserved: boolean, time: number[], observed: number[], prediction: number[],
  reference: {u: number[]; y: number[]; theory_check?: {points: number[][]}}, equilibria: number[],
) {
  const plot = new PydaqMultiPlot({
    hideToolbar: true, linkX: false, title: reserved ? "Independent test" : "Model validation",
    panels: [{
      title: reserved ? "Dynamic fit — independent test data" : "Dynamic fit — validation data",
      xLabel: "Experiment time (s)", yLabel: "Output (V)", x: time,
      releaseGrid: true, readableYTicks: true, height: 150,
      series: [
        {label: reserved ? "Measured (test)" : "Measured (validation)", data: observed},
        {label: reserved ? "Free-run forecast (test)" : "Free-run forecast", data: prediction, dash: [5, 3]},
      ],
    }, {
      title: "Static curve fit — operating points",
      xLabel: "Constant input (V)", yLabel: "Output (V)", x: reference.u,
      releaseGrid: true, readableYTicks: true, height: 150,
      series: [
        {label: "Static reference", data: reference.y},
        {label: "Model equilibria", data: equilibria, dash: [5, 3]},
        ...measuredStaticPoints(reference),
      ],
    }],
  });
  plot.element.classList.add("pareto-detail-plots");
  const actions = document.createElement("details");
  actions.className = "pareto-detail-menu";
  actions.innerHTML = `<summary aria-label="Plot options" title="Plot options">⋯</summary>
    <div role="group" aria-label="Plot actions">
      <button type="button" class="btn-mini" data-detail-reset>Reset view</button>
      <button type="button" class="btn-mini" data-detail-crosshair aria-pressed="false">Crosshair</button>
      <button type="button" class="btn-mini" data-detail-png>Save PNG…</button>
    </div>`;
  const summary = actions.querySelector("summary")!;
  const reset = actions.querySelector<HTMLButtonElement>("[data-detail-reset]")!;
  const crosshair = actions.querySelector<HTMLButtonElement>("[data-detail-crosshair]")!;
  reset.onclick = () => plot.panels.forEach(panel => panel.resetView());
  crosshair.onclick = () => {
    const enabled = crosshair.getAttribute("aria-pressed") !== "true";
    crosshair.setAttribute("aria-pressed", String(enabled));
    plot.panels.forEach(panel => panel.setCrosshairEnabled(enabled));
  };
  actions.querySelector<HTMLButtonElement>("[data-detail-png]")!.onclick = () => plot.exportCompositePng();
  plot.element.append(actions);
  plot.element.addEventListener("contextmenu", event => {
    if (!(event.target as Element).closest("canvas,.u-over")) return;
    event.preventDefault();
    actions.open = true;
    reset.focus();
  });
  actions.addEventListener("keydown", event => {
    if (event.key !== "Escape" || !actions.open) return;
    event.preventDefault();
    event.stopPropagation();
    actions.open = false;
    summary.focus();
  });
  const resize = new ResizeObserver(() => {
    for (const panel of plot.panels) {
      const title = panel.element.querySelector<HTMLElement>(".pydaq-panel-subtitle")!;
      const legend = panel.element.querySelector<HTMLElement>(".pydaq-plot-legend")!;
      const available = panel.element.clientHeight - title.offsetHeight - legend.offsetHeight;
      if (available > 0) panel.setHeight(available);
    }
  });
  plot.panels.forEach(panel => resize.observe(panel.element));
  return {element: plot.element, destroy() { resize.disconnect(); plot.destroy(); }};
}

function openParetoModal(ctx: ViewContext, recording: unknown, fresh = false) {
  const exploratory = !fresh;
  const plots: {destroy():void}[] = [];
  let projection = 0;
  let lastPareto: any = null;
  let selectedIdx = 0, confirmedIndex:number|undefined;
  let scoring=false;
  let refined = false;
  let tab = "front";
  const testedPlots: ReturnType<typeof paretoDetailPlots>[] = [];
  const setup = paretoSetup(ctx);
  const curve = setup.curve;
  const body = document.createElement("div");
  body.setAttribute("data-pareto-modal", "true");
  body.innerHTML = `
    <div>${({poly:"Theoretical",theoretical:"Virtual plant",sweep:"Measured",stored:"Stored",file:"Imported"} as Record<string,string>)[setup.source] ?? escapeHtml(setup.source)} static curve · ${exploratory ? "Exploratory recording" : "Independent test reserved until model selection"}</div>
    <div class="pydaq-row-inline">
      <label>Training <input type="number" min="1" max="98" value="60" data-pareto-train>%</label>
      <label>Validation <input type="number" min="1" max="98" value="20" data-pareto-valid>%</label>
      <span data-pareto-test-percent>Test 20%</span>
      <button type="button" class="pydaq-btn" data-pareto-run>Build Pareto front</button>
    </div>
    <div data-pareto-counts role="status"></div><div data-pareto-theory-check hidden></div>
    <div class="pydaq-row-inline">
      <button class="pydaq-btn" data-pareto-tab="front">01 Pareto front (validation)</button>
      <button class="pydaq-btn" data-pareto-tab="fit">02 Model fit (validation)</button>
      <button class="pydaq-btn" data-pareto-tab="test">03 Model test</button>
    </div>
    <div data-pareto-window></div>
    <div data-pareto-test-panel hidden>
      <div data-pareto-test-bar>
        <span data-pareto-test-notice>${exploratory ? "Independent test data was already used during live exploration." : "Independent test data is reserved until you confirm the selected model."}</span>
        <button type="button" class="pydaq-btn" data-pareto-test title="Confirm the selected model and evaluate it on the reserved test data." ${exploratory ? "hidden" : ""} disabled>Evaluate on test set</button>
      </div>
      <div data-pareto-verdict></div>
    </div>
    <div data-pareto-output></div>
    <div class="pydaq-row-inline" data-pareto-shortcuts>
      <button type="button" class="pydaq-btn" data-pareto-ext-dyn disabled>Best dynamic</button>
      <button type="button" class="pydaq-btn" data-pareto-ext-stat disabled>Best static</button>
      <button type="button" class="pydaq-btn" data-pareto-suggest disabled>Suggested compromise</button>
    </div>
    <div data-pareto-summary></div>
    <div class="pydaq-row-inline" data-pareto-actions>
      <button type="button" class="pydaq-btn" data-pareto-refine ${setup.method==="merr"?"":"hidden"} disabled>Refine with AILS</button>
      <button type="button" class="pydaq-btn" data-pareto-inspect disabled>Equation and residuals…</button>
      <div class="pareto-export-wrap"><button type="button" class="pydaq-btn" aria-expanded="false" data-pareto-export-menu disabled>Export…</button>
      <div class="pareto-export-items" data-pareto-files hidden>
        <button type="button" class="pydaq-btn" data-pareto-save disabled>Save model (.syspy)…</button>
        <button type="button" class="pydaq-btn" data-pareto-export disabled>Export Pareto report (.json)…</button>
      </div></div>
    </div>
  `;

  let revision = 0, active:AbortController|undefined;
  function destroy() {
    active?.abort();revision++;
    testedPlots.forEach(plot => plot.destroy());
    plots.forEach(p => p.destroy());
    body.remove();
  }
  const {dialog} = openPydaqDialog({
    breadcrumb: ["PYDAQ", "Multiobjective identification"],
    body,
    width: "1100px", height: "700px",
    actions:[{label:"Close",attr:"data-pareto-dismiss",onClick:close=>{
      if(active)active.abort();else close();
    }}],
    beforeClose:async()=>{
      if(active){active.abort();return false;}
      if(scoring)return false;
      if(lastPareto){
        const index=confirmedIndex??selectedIdx;
        try{
          const fit=await ctx.runtime.engineCall("pareto_inspect",{index});
          ctx.state.lastModel={...fit,recording,paretoIndex:index};
        }catch(error){status.textContent=String(error);return false;}
      }
      return true;
    },
    onClose:destroy,
  });
  dialog.classList.add("pareto-release-window");
  const dismiss=dialog.querySelector<HTMLButtonElement>("[data-pareto-dismiss]")!;

  const showTab = (name: string) => {
    tab = name;
    body.dataset.paretoActiveTab = name;
    body.querySelectorAll<HTMLButtonElement>("[data-pareto-tab]").forEach(btn => {
      btn.setAttribute("aria-pressed", String(btn.dataset.paretoTab === name));
    });
    for (const key of ["front", "fit", "test-panel", "shortcuts"]) {
      const panel = body.querySelector<HTMLElement>(`[data-pareto-${key}]`);
      if (panel) panel.hidden = name !== (key === "test-panel" ? "test" : key === "shortcuts" ? "front" : key);
    }
  };
  body.querySelectorAll<HTMLButtonElement>("[data-pareto-tab]").forEach(btn => {
    btn.onclick = () => showTab(btn.dataset.paretoTab!);
  });

  const shortcuts=body.querySelector<HTMLElement>("[data-pareto-shortcuts]")!;
  const placeShortcuts=(out:HTMLElement)=>{
    out.querySelector("[data-pareto-chart]")?.parentElement?.append(shortcuts);
  };
  const columns = (gain:boolean) => '<td aria-hidden="true"></td>' + ["Model","Weights","Terms","Dynamic RRSE (val)","Static MAE (val, V)",...(gain ? ["Gain MAE"] : [])]
    .map(label=>`<th scope="col">${label}</th>`).join("");
  const renderParetoResults = () => {
    const out = body.querySelector<HTMLElement>("[data-pareto-output]")!;
    if (!lastPareto) {
      out.innerHTML = `<div class="pareto-front-split" data-pareto-front><div><div data-pareto-chart></div></div>
        <table class="data-table" data-pareto-table><thead><tr>${columns(false)}</tr></thead><tbody></tbody></table></div>
        <div data-pareto-fit></div>`;
      const empty = new PydaqParetoScatter({xLabel:"Dynamic RRSE (validation)", yLabel:"Static MAE (validation, V)",
        height:463, points:[]});
      const detail = paretoDetailPlots(false, [], [], [], {u: [], y: []}, []);
      plots.push(empty, detail);
      out.querySelector("[data-pareto-chart]")!.append(empty.element);
      placeShortcuts(out);
      out.querySelector("[data-pareto-fit]")!.append(detail.element);
      showTab(tab); return;
    }
    plots.forEach((p) => p.destroy());
    plots.length = 0;

    const pts: any[] = lastPareto.points;
    const frontSet = new Set<number>(lastPareto.front_indices || []);
    const selPt = pts[selectedIdx] || pts[0];
    const fmt = (v:number,n=5) => Number.isFinite(v) ? String(Number(v.toPrecision(n))) : "Unavailable";
    const name = (i:number) => [pts[i].method === "reference" ? "FROLS/AIC reference" : pts[i].method.toUpperCase(),
      ...(frontSet.has(i) ? ["Pareto"] : []),
      ...Object.entries(lastPareto.report.extremes).filter(([,idx]) => idx===i).map(([key]) => "Best "+key)].join(" · ");
    const weights = (i:number,n:number) => pts[i].method==="reference" ? "—" : [pts[i].w_dyn,pts[i].w_stat,pts[i].w_gain]
      .filter(v => v !== undefined).map(v => fmt(v,n)).join(" / ");
    body.querySelector("[data-pareto-summary]")!.textContent = `${name(selectedIdx)} · ${selPt.n_terms} terms · Dynamic RRSE (val) ${fmt(selPt.dynamic_rrse,4)} · Static MAE ${fmt(selPt.static_rmse,4)} V`
      + (selPt.method==="reference" ? "" : " · Weights "+weights(selectedIdx,3));
    const tableRows = pts
      .map(
        (pt, i) => `<tr class="${i === selectedIdx ? "selected-row" : ""}" tabindex="${i===selectedIdx?0:-1}" aria-selected="${i===selectedIdx}" data-pareto-row="${i}"><th scope="row">${i+1}</th>
          <td title="${escapeHtml(name(i))}">${escapeHtml(name(i))}</td><td>${weights(i,2)}</td><td>${pt.n_terms}</td>
          <td>${fmt(pt.dynamic_rrse)}</td><td>${fmt(pt.static_rmse)}</td>
          ${lastPareto.include_static_gain ? `<td>${fmt(pt.gain_rmse)}</td>` : ""}
        </tr>`,
      )
      .join("");
    const eqList = selPt.equilibria || lastPareto.equilibria || [];
    const eqRows = eqList
      .map(
        (eq: any) =>
          `<tr><td>${eq.u.toFixed(2)} V</td><td>${eq.y.toFixed(3)} V</td><td>${eq.spectral_radius !== null && eq.spectral_radius !== undefined ? eq.spectral_radius.toFixed(4) : "—"}</td><td>${escapeHtml(eq.stability)}</td></tr>`,
      )
      .join("");

    out.innerHTML = `
      ${refined ? `<div class="ok-badge" data-pareto-refined-badge style="margin-bottom:6px">Refined with AILS (${lastPareto.weights.length} weight combinations)</div>` : ""}
      <div data-pareto-front data-selected="${selectedIdx}" class="pareto-front-split"><div><select data-pareto-projection aria-label="Objective projection" ${lastPareto.include_static_gain ? "" : "hidden"}><option>Dynamic / static</option><option>Dynamic / gain</option><option>Static / gain</option></select><div data-pareto-chart></div></div><div style="overflow:auto">
      <table class="data-table" data-pareto-table style="margin-bottom:10px">
        <thead><tr>${columns(lastPareto.include_static_gain)}</tr></thead>
        <tbody>${tableRows}</tbody>
      </table></div></div>
      <div data-pareto-fit>
      <div class="pareto-fit-footer"><div data-pareto-fit-diagnostics></div>
      <details data-pareto-extra><summary>Equilibria and local stability</summary>
      <h4 style="margin:8px 0 6px;color:var(--ink-heading)">Identified NARX Equilibria &amp; Local Stability</h4>
      <table class="data-table" data-pareto-eq-table>
        <thead><tr><th>u*</th><th>y* (model)</th><th>|λ|</th><th>Stability</th></tr></thead>
        <tbody>${eqRows}</tbody>
      </table></details></div></div>
    `;

    const picker = out.querySelector<HTMLSelectElement>("[data-pareto-projection]")!;
    picker.selectedIndex = projection;
    picker.onchange = () => {projection=picker.selectedIndex; renderParetoResults();};
    const [xAxis,yAxis] = [[0,1],[0,2],[1,2]][projection];
    const axes = ["Dynamic RRSE (validation)", "Static MAE (validation, V)", "Gain MAE (validation, V/V)"];
    const extremes = lastPareto.report.extremes;
    const pFront = new PydaqParetoScatter({
      xLabel:axes[xAxis], yLabel:axes[yAxis], height:463, selectedIndex:selectedIdx,
      points:pts.map((pt,i):ParetoScatterPoint => {
        const scores=[pt.dynamic_rrse,pt.static_rmse,pt.gain_rmse];
        const dynamic=i===extremes.dynamic, stat=i===extremes.static;
        return {x:scores[xAxis], y:scores[yAxis], label:name(i), isPareto:frontSet.has(i),
          shape:dynamic && stat ? "star" : dynamic ? "triangle" : stat ? "square" : pt.method==="reference" ? "diamond" : "circle"};
      }), onSelect:i => {selectedIdx=i; renderParetoResults();},
    });
    const detail = paretoDetailPlots(false, lastPareto.validation_time, lastPareto.validation_y,
      selPt.prediction, lastPareto.static_curve, selPt.static_pred);
    const model = lastPareto.report.models[selectedIdx];
    const stability: string[] = model.equilibrium_stability;
    const noRecursion = stability.filter(value => value === "no_output_dynamics").length;
    const costs = model.training_costs;
    const diagnostic = [
      `Local stability · ${stability.length}/${lastPareto.static_curve.u.length} operating points`
        + (noRecursion ? ` · ${noRecursion} without output dynamics` : ""),
      `Static training MAE ${fmt(model.static_training_mae)} V`,
      ...(costs?.length ? ["AILS Training SSE · " + costs.map((cost: number, i: number) =>
        `${["dynamic", "static function", "static gain"][i]} ${fmt(cost)}`).join(" · ")] : []),
    ];
    out.querySelector("[data-pareto-fit-diagnostics]")!.textContent = diagnostic.join("\n");
    plots.push(pFront, detail);
    out.querySelector("[data-pareto-chart]")!.append(pFront.element);
    placeShortcuts(out);
    out.querySelector("[data-pareto-fit]")!.prepend(detail.element);
    showTab(tab);

    out.querySelectorAll<HTMLTableRowElement>("[data-pareto-row]").forEach((tr) => {
      tr.addEventListener("click", () => {
        selectedIdx = Number(tr.dataset.paretoRow);
        renderParetoResults();
      });
      tr.addEventListener("keydown",event=>{
        const i=Number(tr.dataset.paretoRow);
        const next=event.key==="Home"?0:event.key==="End"?pts.length-1:event.key==="ArrowUp"?Math.max(0,i-1):event.key==="ArrowDown"?Math.min(pts.length-1,i+1):null;
        if(next==null)return;
        event.preventDefault();selectedIdx=next;renderParetoResults();
        out.querySelector<HTMLElement>(`[data-pareto-row="${next}"]`)?.focus();
      });
    });
  };

  const actions = body.querySelectorAll<HTMLButtonElement>("[data-pareto-actions] button, [data-pareto-shortcuts] button, [data-pareto-test], [data-pareto-run]");
  const train = body.querySelector<HTMLInputElement>("[data-pareto-train]")!;
  const valid = body.querySelector<HTMLInputElement>("[data-pareto-valid]")!;
  const shares = () => [train.valueAsNumber, valid.valueAsNumber, 100 - train.valueAsNumber - valid.valueAsNumber];
  const status = body.querySelector<HTMLElement>("[data-pareto-counts]")!;
  const partitionPlan = () => {
    const [tr, va, te] = shares();
    body.querySelector("[data-pareto-test-percent]")!.textContent = `Test ${te}%`;
    const n = (recording as {time?:number[]} | undefined)?.time?.length;
    const a = Math.floor((n??0)*tr/100), b = Math.floor((n??0)*(tr+va)/100);
    const positive = shares().every(v => Number.isInteger(v) && v > 0);
    const ok = positive && (!n || Math.min(a,b-a,n-b) >= Math.max(identificationArgs().out_lag, identificationArgs().inp_lag)+2);
    body.querySelector<HTMLButtonElement>("[data-pareto-run]")!.disabled = !ok || !!lastPareto?.tested;
    status.textContent = !ok ? "Reserve positive training, validation and test intervals with enough lag history." :
      `${n ? a+" training / "+(b-a)+" validation / "+(n-b)+" test samples · " : ""}${setup.count} weight combinations`;
  };
  train.oninput = valid.oninput = partitionPlan;
  partitionPlan();
  renderParetoResults();
  const runSweep = async (refining=false) => {
    const out = body.querySelector<HTMLElement>("[data-pareto-output]")!;
    if(active)return;
    const token = ++revision, controller=active=new AbortController();
    let job:{job:number}|undefined;
    dismiss.textContent="Cancel";dismiss.dataset.paretoCancel="";
    const method = refining ? "ails" : setup.method;
    const staticSource = setup.source === "poly" ? "theoretical" : setup.source;
    actions.forEach(btn => btn.disabled = true);
    train.disabled = valid.disabled = true;
    out.innerHTML = `<p>Evaluating ${method.toUpperCase()} multiobjective candidates…</p>`;
    try {
      const args = identificationArgs();
      job = await ctx.runtime.engineCall<{job:number}>("run_pareto_analysis", {
        ...args, cooperative:true, shares:shares(), exploratory, recording, refine_index: refining ? selectedIdx : undefined,
        method,
        static_source: refining ? lastPareto.static_source : staticSource,
        static_recording: refining ? lastPareto.static_curve : curve,
        static_points: setup.points, branch: setup.branch, static_low: setup.low, static_high: setup.high,
        include_static_gain: method === "ails" && setup.gain,
        count: setup.count,
      });
      let result;
      while (!controller.signal.aborted && body.isConnected && revision===token) {
        const step=await ctx.runtime.engineCall("pareto_advance",job);
        if(step.result){result=step.result;job=undefined;break;}
        status.textContent=`${step.phase} · ${step.completed} / ${step.total}`;
        if(step.phase==="Publishing validated family")dismiss.disabled=true;
      }
      if (!result)throw Error("Cancelled. The previous Pareto front is still available.");
      if (!body.isConnected || revision !== token) return;
      refined=refining;
      lastPareto = result;
      const check = result.report.theory_check;
      const note = body.querySelector<HTMLElement>("[data-pareto-theory-check]")!;
      note.hidden = !check;
      if (check) note.textContent = `Theory vs experiment · RMSE ${Number(check.rmse.toPrecision(5))} V · Bias ${Number(check.bias.toPrecision(5))} V · ${check.samples} measured points`;
      status.textContent = `${lastPareto.points.length} distinct validated models · ${lastPareto.front_indices.length} Pareto models · ${lastPareto.rejected.length} rejected`;
      recording = lastPareto.recording;
      selectedIdx = lastPareto.suggestion;
      actions.forEach(btn => btn.disabled = false);
      body.querySelector<HTMLButtonElement>("[data-pareto-test]")!.disabled = result.report.exploratory || lastPareto.tested;
      const refine=body.querySelector<HTMLButtonElement>("[data-pareto-refine]")!;
      refine.hidden=result.method!=="merr";refine.disabled=refine.hidden||lastPareto.tested;
      if (lastPareto.tested) body.querySelector("[data-pareto-window]")!.textContent = "Reserved partition already tested.";
      renderParetoResults();
    } catch (err) {
      if (token !== revision) return;
      if(controller.signal.aborted){
        renderParetoResults();
        if(lastPareto)actions.forEach(btn=>btn.disabled=false);
        body.querySelector<HTMLButtonElement>("[data-pareto-test]")!.disabled=!lastPareto||lastPareto.report.exploratory||lastPareto.tested;
        body.querySelector<HTMLButtonElement>("[data-pareto-refine]")!.disabled=!lastPareto||lastPareto.method!=="merr"||lastPareto.tested;
        status.textContent="Cancelled. The previous Pareto front is still available.";
      } else if(lastPareto) {
        renderParetoResults();
        actions.forEach(btn=>btn.disabled=false);
        body.querySelector<HTMLButtonElement>("[data-pareto-test]")!.disabled=lastPareto.report.exploratory||lastPareto.tested;
        body.querySelector<HTMLButtonElement>("[data-pareto-refine]")!.disabled=lastPareto.method!=="merr"||lastPareto.tested;
        status.textContent=String(err);
      } else out.innerHTML = `<div class="pydaq-notice-warn">${escapeHtml(err instanceof Error ? err.message : String(err))}</div>`;
    } finally {
      if(job)await ctx.runtime.engineCall("pareto_cancel",job).catch(()=>{});
      active=undefined;delete dismiss.dataset.paretoCancel;dismiss.textContent="Close";dismiss.disabled=false;
      if (token === revision) {
        train.disabled = valid.disabled = !!lastPareto;
        body.querySelector<HTMLButtonElement>("[data-pareto-run]")!.disabled = !!lastPareto?.tested;
      }
    }
  };

  body.querySelector("[data-pareto-run]")!.addEventListener("click", () => {
    void runSweep();
  });
  body.querySelector("[data-pareto-refine]")!.addEventListener("click", () => {
    void runSweep(true);
  });
  body.querySelector("[data-pareto-suggest]")!.addEventListener("click", () => {
    selectedIdx = lastPareto.suggestion;
    renderParetoResults();
  });
  body.querySelector("[data-pareto-inspect]")!.addEventListener("click", async () => {
    try {
      const fit = await ctx.runtime.engineCall("pareto_inspect", { index: selectedIdx });
      if (body.isConnected) openResultsDialog(ctx, { ...fit, recording }, "pareto");
    } catch (err) {
      body.querySelector("[data-pareto-window]")!.textContent = String(err);
    }
  });
  body.querySelector("[data-pareto-ext-dyn]")!.addEventListener("click", () => {
    if (lastPareto?.extremes) {
      selectedIdx = lastPareto.extremes.dynamic_best;
      renderParetoResults();
    }
  });
  body.querySelector("[data-pareto-ext-stat]")!.addEventListener("click", () => {
    if (lastPareto?.extremes) {
      selectedIdx = lastPareto.extremes.static_best;
      renderParetoResults();
    }
  });
  body.querySelector("[data-pareto-test]")!.addEventListener("click", async () => {
    if(!lastPareto || lastPareto.tested || exploratory || scoring)return;
    const index = selectedIdx;
    confirmedIndex=index;lastPareto.tested=true;scoring=true;
    for (const name of ["run", "refine", "test"]) {
      body.querySelector<HTMLButtonElement>("[data-pareto-" + name + "]")!.disabled = true;
    }
    const verdict = body.querySelector<HTMLElement>("[data-pareto-verdict]")!;
    verdict.textContent = `Scoring the reserved test for model ${index+1}…`;
    try {
      const score = await ctx.runtime.engineCall("pareto_test", { index });
      if (!body.isConnected) return;
      lastPareto.test = { ...score, index };
      lastPareto.tested = true;
      train.disabled = valid.disabled = true;
      const observed:number[] = score.measured, prediction:number[] = score.prediction;
      const mean = observed.reduce((a,b)=>a+b,0)/observed.length;
      const square = observed.reduce((a,v,i)=>a+(v-prediction[i])**2,0);
      const mae = observed.reduce((a,v,i)=>a+Math.abs(v-prediction[i]),0)/observed.length;
      const total = observed.reduce((a,v)=>a+(v-mean)**2,0);
      const fmt = (x:number,n=5) => String(Number(x.toPrecision(n)));
      verdict.innerHTML = `<strong data-pareto-score>Reserved test RRSE ${fmt(score.reserved_rrse)} · RMSE ${fmt(Math.sqrt(square/observed.length))} V · MAE ${fmt(mae)} V · R² ${fmt(1-square/total)} · Model ${index+1} · ${observed.length} scored samples</strong>`;
      body.querySelector("[data-pareto-test-notice]")!.textContent = `Independent test completed for model ${index+1}.`;
      const reference = lastPareto.static_curve, point = lastPareto.points[index];
      const test = paretoDetailPlots(true, score.time, observed, prediction, reference, point.static_pred);
      const diagnosed = lastPareto.report.models[index].equilibrium_stability.length;
      const diagnostic = document.createElement("div");
      diagnostic.setAttribute("data-pareto-test-diagnostics", "");
      diagnostic.textContent = `Local stability · ${diagnosed}/${reference.u.length} operating points · Static MAE (val) ${fmt(point.static_rmse, 4)} V`;
      testedPlots.push(test);
      verdict.append(test.element, diagnostic);
      showTab("test");
    } catch (err) {
      showTab("test");
      verdict.textContent = `Reserved test unavailable for model ${index+1} · ${err}`;
    } finally {scoring=false;}
  });
  const menu = body.querySelector<HTMLButtonElement>("[data-pareto-export-menu]")!;
  const files = body.querySelector<HTMLElement>("[data-pareto-files]")!;
  const toggleFiles = (open:boolean) => {files.hidden=!open;menu.setAttribute("aria-expanded",String(open));};
  menu.onclick = () => toggleFiles(files.hidden);
  body.querySelector<HTMLButtonElement>("[data-pareto-save]")!.onclick = async () => {
    toggleFiles(false);
    try {
      const fit = await ctx.runtime.engineCall("pareto_inspect",{index:selectedIdx});
      downloadBase64("pareto.syspy", fit.syspy_b64);
    } catch (err) {body.querySelector("[data-pareto-window]")!.textContent=String(err);}
  };
  body.querySelector("[data-pareto-export]")!.addEventListener("click", () => {
    toggleFiles(false);
    if (lastPareto) downloadText("pareto_analysis.json", JSON.stringify({...lastPareto.report, selected:selectedIdx, test:lastPareto.test ?? null,
      tested_index:confirmedIndex ?? null, test_rrse:lastPareto.test?.reserved_rrse ?? null}, null, 2), "application/json");
  });

}

export function initPhase7Handlers(): void {
  registerPhase7Handlers({
    openLive: (ctx,cfg,session,note) => openLiveIdentificationModal(ctx,session,note,cfg.multiobjective),
    openStaticSweep: (ctx) => openStaticSweepModal(ctx),
    configurePareto: (ctx, cfg, applied) => configurePareto(ctx, cfg.inCh, true,[cfg.aoMin,cfg.aoMax], applied),
    preparePareto: async ctx => {
      if (paretoSetup(ctx).source !== "sweep") return true;
      return new Promise<boolean>(resolve => openStaticSweepModal(ctx,resolve));
    },
    openPareto: (ctx, cfg, recording, fresh) => {
      if (!fresh) {
        const samples=(recording as {u?:number[]}).u;
        const limits=samples?.length?samples.reduce<[number,number]>(([lo,hi],v)=>[Math.min(lo,v),Math.max(hi,v)],[Infinity,-Infinity]):undefined;
        configurePareto(ctx, cfg.inCh, false, limits, () => openParetoModal(ctx, recording));
      }
      else openParetoModal(ctx, recording, true);
    },
  });
}
