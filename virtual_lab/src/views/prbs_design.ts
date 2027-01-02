import { openPydaqDialog } from "../components/modal";
import { PydaqPlotCanvas, type PlotSeries } from "../components/plot_canvas";
import { sampleClock } from "../utils/stream_plot";
import type { ViewContext } from "./context";

interface Timing { ts: number; duration: number; bits: number; hold: number }

export async function clockStepProbe(ctx:ViewContext,args:Record<string,unknown>,signal:AbortSignal,
    update:(frame:any, first:number)=>void=()=>{}){
  let frame=await ctx.runtime.engineCall("prbs_probe_start",{...args,clocked:true});
  const {session}=frame;
  let period=frame.period,first=frame.first,origin=performance.now(),finished=false;
  try{
    while(!signal.aborted){
      if(frame.stage==="clock"){
        period=frame.period;first=frame.first;origin=performance.now();
      }else if(frame.plan){
        finished=true;
        update(frame,first);
        return frame.plan;
      }else update(frame,first);
      let count=1;
      if(frame.stage==="confirm"){
        if(!await sampleClock([frame.deadline],origin,signal,()=>{}))return;
      }else if(frame.stage==="estimate"||frame.stage==="design"){
        await new Promise<void>(resolve=>requestAnimationFrame(()=>resolve()));
      }else{
        const seen=frame.time.length,batch=seen?Math.max(1,Math.round(.048/period)):1;
        if(!await sampleClock([first+(seen+batch-1)*period],origin,signal,()=>{}))return;
        count=Math.max(1,Math.min(256,1+Math.floor(((performance.now()-origin)/1000-first)/period)-seen));
      }
      if(signal.aborted)return;
      frame=await ctx.runtime.engineCall("prbs_probe_next",{session,count});
    }
  }finally{
    if(!finished)await ctx.runtime.engineCall("prbs_probe_cancel",{session}).catch(()=>{});
  }
}

async function measure(ctx: ViewContext, args: Record<string, unknown>) {
  const body = document.createElement("div");
  body.className = "prbs-probe-body";
  body.innerHTML = '<strong>Auto-designing PRBS — please wait</strong><p role="status" data-probe-stage>Step 1 of 3 · Measuring step response…</p><progress aria-label="PRBS design progress"></progress>';
  const progress = body.querySelector("progress")!;
  const command: PlotSeries = {label:"Applied step",data:[],color:"#005452",stepMode:true};
  const plot = new PydaqPlotCanvas({xLabel:"Time (s)",yLabel:"Voltage (V)",x:[],
    series:[command, {label:"Measured output",data:[],color:"#973909"}],
    showPwmAxis:ctx.state.boardFamily==="arduino" && args.mode!=="simulation",
    height:232,hideToolbar:true,desktopAxes:true,releaseGrid:true});
  body.append(plot.element);
  const controller = new AbortController();
  let accepted = false;
  let dismiss!: () => void;
  const dismissed = new Promise<void>(resolve => { dismiss = resolve; });
  const {dialog} = openPydaqDialog({
    breadcrumb: ["PYDAQ", "Auto-designing PRBS"], body, width:"580px",height:"380px",
    footerLeft:"Wait for the design to finish, then select Continue.",
    actions: [
      {label:"Continue", primary:true, attr:"data-probe-continue", disabled:true,
        onClick:close=>{accepted=true;close();}},
      {label:"Cancel", attr:"data-probe-stop", onClick:close=>close()},
    ],
    onClose: () => {
      controller.abort();
      plot.destroy();
      dismiss();
    },
  });
  dialog.classList.add("prbs-probe-window");
  const status = body.querySelector("p")!;
  let previous = 0;
  try {
    const plan=await clockStepProbe(ctx,args,controller.signal,(result,first)=>{
      const {time,input,output}=result.plan?.step_probe??result;
      if(time.length){
        previous=time.at(-1);
        status.dataset.probeElapsed=String(previous);
        // Only paired probes start one tick after the first command.
        command.stepMode = first > 0 ? "preceding" : true;
        plot.setSeriesData(time,[input,output]);
      }
      if(result.stage==="estimate"||result.stage==="design"){
        progress.max=100;progress.value=result.stage==="estimate"?65:90;
        status.textContent=result.stage==="estimate"?"Step 2 of 3 · Estimating plant dynamics…":"Step 3 of 3 · Designing PRBS…";
      }else if(!result.plan && result.stage!=="confirm"){
        progress.max=100;progress.value=20;
        status.textContent=`Step 1 of 3 · Applying step response (${args.ao_min} → ${args.ao_max} V)…`;
      }
    });
    if (!plan || controller.signal.aborted) return;
    progress.max = progress.value = 100;
    status.textContent = `Step complete · ${previous.toFixed(3)} s · τ ${plan.tau_s.toPrecision(3)} s · Settling ${plan.settling_s.toPrecision(3)} s · ${plan.prbs_bits} bits · ${plan.var_tb} samples per bit`;
    const next = dialog.querySelector<HTMLButtonElement>("[data-probe-continue]")!;
    next.disabled = false;
    next.focus();
    await dismissed;
    return accepted ? plan : undefined;
  } catch (error) {
    if (controller.signal.aborted) return;
    status.textContent = String(error);
    dialog.querySelector<HTMLElement>("[data-probe-stop]")!.textContent = "Close";
    await dismissed;
    throw error;
  }
}

// Match the release's four significant digits, including signed, padded exponents.
function fourDigits(value: number): string {
  if (!value) return "0";
  const rounded = Number(value.toPrecision(4));
  const exponent = Math.floor(Math.log10(Math.abs(rounded)));
  if (exponent >= -4 && exponent < 4) return String(rounded);
  const [mantissa, power] = rounded.toExponential().split("e");
  const n = Number(power);
  return mantissa + "e" + (n < 0 ? "-" : "+") + String(Math.abs(n)).padStart(2,"0");
}

function chooseTiming(timing: {reason: string; suggested: Timing; keep: Timing}, tau: number, settling: number) {
  return new Promise<Timing | undefined>(resolve => {
    const body = document.createElement("div");
    body.className = "prbs-timing-body";
    body.innerHTML = '<div class="timing-heading"><strong>Measured plant dynamics</strong></div><div class="timing-reason"></div><div class="timing-grid"><table><thead><tr><th scope="col">Parameter</th><th scope="col">Your setting</th><th scope="col">Suggested by PYDAQ</th></tr></thead><tbody></tbody></table></div>';
    body.querySelector(".timing-heading")!.append(` · τ = ${fourDigits(tau)} s · Settling time = ${fourDigits(settling)} s`);
    body.querySelector(".timing-reason")!.textContent = timing.reason;
    const tbody = body.querySelector("tbody")!;
    const row = (...cells: string[]) => {
      const tr = tbody.insertRow();
      cells.forEach(text => {tr.insertCell().textContent = text;});
    };
    const {keep, suggested} = timing;
    const timeRow = (label: string, before: number, after: number, threshold: number) =>
      row(label, fourDigits(before) + " s", Math.abs(after-before) > threshold ?
        fourDigits(after) + " s" : fourDigits(before) + " s (unchanged)");
    timeRow("Sample period (Ts)", keep.ts, suggested.ts, 1e-9);
    // Both workbench callers show the session duration when they request a decision.
    timeRow("Session duration", keep.duration, suggested.duration, 1e-8);
    row("PRBS (Bits / Tb_var)", "—", `${suggested.bits} bits / ${suggested.hold} ${suggested.hold===1?"sample":"samples"} (${fourDigits(suggested.ts*suggested.hold)} s/bit)`);
    let selection: Timing | undefined;
    const {dialog} = openPydaqDialog({
      breadcrumb: ["PYDAQ", "PRBS timing suggestion"], body, width:"620px", height:"315px",
      actions: [
        {label: "Cancel", attr: "data-timing-cancel", onClick: close => close()},
        {label: "Keep my settings", attr: "data-timing-keep",
          onClick: close => { selection = keep; close(); }},
        {label: "Use suggested and continue", primary: true, attr: "data-timing-suggested",
          onClick: close => { selection = suggested; close(); }},
      ],
      onClose: () => resolve(selection),
    });
    dialog.classList.add("prbs-timing-window");
  });
}

export async function designPrbs(ctx: ViewContext, args: Record<string, unknown>) {
  const plan = args.step_files || args.use_last_step
    ? await ctx.runtime.engineCall("design_auto_prbs", args) : await measure(ctx, args);
  if (!plan) return;
  const timing: Timing | undefined = plan.timing.reason ? await chooseTiming(plan.timing, plan.tau_s, plan.settling_s) : plan.timing.keep;
  if (!timing) return;
  const step=args.identification_probe && plan.source==="Virtual Plant Step Probe" ? plan.step_probe : undefined;
  const recipe={bits:timing.bits,hold:timing.hold,
    probe:step ? {time:step.time,input:step.input,output:step.output} : undefined,
    periods:Number(plan.timing_periods[timing===plan.timing.suggested?"suggested":"keep"]),
    tau_s:Number(plan.tau_s),settling_s:Number(plan.settling_s),delay_s:Number(plan.delay_s),source:String(plan.source)};
  return {plan, timing, recipe};
}
