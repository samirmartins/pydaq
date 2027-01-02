import { PydaqParetoScatter, type ParetoScatterPoint } from "../components/plot_canvas";
import type { ViewContext } from "./context";
import { paretoSetup } from "./pareto_setup";

export function liveParetoPanel(ctx:ViewContext, host:HTMLElement, selected:(model:any, result:any, label:string)=>void) {
  const setup=paretoSetup(ctx), body=document.createElement("div");
  body.dataset.paretoModal="true";
  body.innerHTML='<div><strong>Exploratory live Pareto</strong><span data-live-design></span></div><p>Polynomial basis · least squares · FROLS/AIC reference</p><div data-pareto-chart></div><div data-pareto-summary role="status"></div><div data-live-stability></div><details><summary>Candidate table</summary><table class="data-table" data-pareto-table><thead><tr><th>Model</th><th>Dynamic RRSE</th><th>Static MAE (V)</th></tr></thead><tbody></tbody></table></details>';
  body.querySelector("[data-live-design]")!.textContent=` · ${setup.method.toUpperCase()} · ${setup.preview} weights · ${setup.gain?"2 objectives live (gain offline)":"2 objectives"} · ${setup.source} static curve`;
  const summary=body.querySelector<HTMLElement>("[data-pareto-summary]")!;
  const tbody=body.querySelector("tbody")!;
  let generation=0, choice=0, family:any, window:any, selection:Promise<any>|undefined;
  const label=(i:number)=> family.points[i].method==="reference"?"FROLS/AIC reference":family.points[i].method.toUpperCase();
  const plot=new PydaqParetoScatter({xLabel:"Dynamic RRSE (validation)", yLabel:"Static MAE (validation, V)",height:245,points:[],
    onSelect:i=>{void choose(i);}});
  body.querySelector("[data-pareto-chart]")!.append(plot.element);
  host.append(body);
  function choose(i:number) {
    if(!family?.points[i])return;
    const current=++choice, point=family.points[i], token=family.publication, activeWindow=window;
    plot.setData({selectedIndex:i});
    [...tbody.rows].forEach((tr,n)=>{tr.classList.toggle("selected-row",n===i);tr.setAttribute("aria-selected",String(n===i));});
    const pretty=(v:number)=>Number(v.toPrecision(4));
    const name=`${label(i)} · ${point.n_terms} terms · Dynamic RRSE ${pretty(point.dynamic_rrse)} · Static MAE ${pretty(point.static_rmse)} V`;
    summary.textContent=name;
    body.querySelector("[data-live-stability]")!.textContent=`Local stability · ${family.report.models[i].equilibrium_stability.length}/${family.static_curve.u.length} operating points`;
    selection=ctx.runtime.engineCall("pareto_inspect",{publication:token,index:i}).then(model=>{
      if(current===choice && body.isConnected)selected(model,activeWindow,name);
      return {model,recording:activeWindow.recording};
    });
    void selection.catch(error=>{if(current===choice)summary.textContent=String(error);});
    return selection;
  }
  async function refresh(next:any) {
    if(!next?.snapshot)return;
    const revision=++generation,{start_index:start,split_index:split,end_index:end}=next.snapshot;
    try {
      if(!setup.curve)throw Error("Select a completed static curve before live identification.");
      const fit=await ctx.runtime.engineCall("run_pareto_analysis",{
        ...next.kept_model.settings, ...next.snapshot.settings,
        recording:next.recording,live_window:[start,split,end],live_active:true,exploratory:true,
        static_recording:setup.curve,count:setup.preview,method:setup.method,include_static_gain:false,
      });
      if(generation!==revision || !body.isConnected)return;
      family=fit;window=next;body.dataset.windowEnd=String(end);tbody.replaceChildren();
      const points:ParetoScatterPoint[]=fit.points.map((p:any,i:number)=>{
        const tr=tbody.insertRow();tr.dataset.paretoRow=String(i);tr.tabIndex=0;
        [label(i),p.dynamic_rrse.toPrecision(5),p.static_rmse.toPrecision(5)].forEach(text=>{tr.insertCell().textContent=text;});
        tr.onclick=()=>{void choose(i);};
        tr.onkeydown=event=>{if(event.key==="Enter"||event.key===" "){event.preventDefault();void choose(i);}};
        const dyn=fit.report.extremes.dynamic===i,stat=fit.report.extremes.static===i;
        return {x:p.dynamic_rrse,y:p.static_rmse,label:label(i),isPareto:fit.front_indices.includes(i),
          shape:dyn&&stat?"star":dyn?"triangle":stat?"square":p.method==="reference"?"diamond":"circle"};
      });
      plot.setData({points,selectedIndex:fit.suggestion});
      await choose(fit.suggestion);
    } catch(error) {
      if(generation===revision && body.isConnected)summary.textContent=(family?"Showing the last valid model. ":"")+String(error);
    }
  }
  return {refresh, keep:()=>selection, destroy:()=>{generation++;choice++;plot.destroy();body.remove();}};
}
