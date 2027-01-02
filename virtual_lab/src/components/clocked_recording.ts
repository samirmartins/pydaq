import {PydaqPlotCanvas} from "./plot_canvas";
import {sampleClock} from "../utils/stream_plot";
import type {ViewContext} from "../views/context";
import {downloadZip} from "../utils/download";
import {openPydaqDialog} from "./modal";

function openIdentificationCollectionPlot(family:"arduino"|"nidaq",time:number[],writes:number[],input:number[],output:number[]) {
  const arduino=family==="arduino",board=arduino?"Arduino":"NI-DAQ";
  const title=`System Identification — Data Collection (${board})`;
  const height=()=>Math.max(150,Math.min(560,Math.floor(window.innerHeight*.9))-240);
  const x=writes[0]<time[0]?[writes[0],...time]:time;
  const plot=new PydaqPlotCanvas({
    title,x,xLabel:"Time (s)",yLabel:"Voltage (V)",live:true,desktopAxes:true,releaseGrid:true,
    showPwmAxis:arduino,height:height(),
    series:[
      {label:"Output",data:output,clock:time},
      {label:"Input",data:input,clock:writes,stepMode:true},
    ],
  });
  const body=document.createElement("div"),summary=document.createElement("p");
  body.dataset.identificationFinalPlot="";
  summary.textContent=`${time.length} confirmed samples · Simulated device clock`;
  body.append(summary,plot.element);
  const resize=()=>plot.setHeight(height());
  window.addEventListener("resize",resize);
  return new Promise<void>(resolve=>openPydaqDialog({breadcrumb:["PYDAQ","System Identification","Data Collection"],headerRight:board,
    body,width:"960px",height:"560px",onClose:()=>{
      window.removeEventListener("resize",resize);
      plot.destroy();
      resolve();
    }}));
}

/** Collect the identification record on real device ticks. No future plant state
 * or reserved observations are copied to the display during acquisition. */
export async function collectIdentification(pane:HTMLElement,ctx:ViewContext,cfg:{ts:number;session_duration:number;[key:string]:unknown},
  kind:"ordinary"|"offline"|"pareto",savePartial=false) {
  const start=await ctx.runtime.engineCall("prepare_offline_recording",{
    ...cfg,clocked:true,native_archive:savePartial,include_raw_clock:true,
  });
  const {session,total,first,period}=start;
  const origin=performance.now();
  const family=ctx.state.boardFamily;
  const finalPlot=kind!=="offline"&&ctx.state.plotMode==="end";
  const box=document.createElement("section"),controller=new AbortController();
  const stop=()=>controller.abort();
  const title=kind==="ordinary"?"System identification":kind==="offline"?"Collecting search data · reserved test hidden":"Pareto identification · Dynamic data collection";
  box.className="pydaq-section";box.dataset.sampledOperation="";
  box.innerHTML='<strong></strong> <span role="status" data-sample-count="0"></span> <progress></progress> <button class="pydaq-btn" type="button" data-sample-stop>Stop</button>';
  box.querySelector("strong")!.textContent=title;box.querySelector("button")!.onclick=stop;
  const progress=box.querySelector("progress")!,status=box.querySelector<HTMLElement>("[data-sample-count]")!;
  progress.max=total;
  const board=family==="arduino"?"Arduino":"NI-DAQ";
  const height=()=>Math.max(150,Math.min(560,Math.floor(window.innerHeight*.9))-240);
  const graph=kind!=="offline"&&ctx.state.plotMode==="realtime"?new PydaqPlotCanvas({
    title:"System Identification — Data Collection ("+board+")",x:[],xLabel:"Time (s)",yLabel:"Voltage (V)",height:height(),live:true,desktopAxes:true,releaseGrid:true,
    showPwmAxis:family==="arduino",
    series:[{label:"Applied input",data:[],stepMode:true},{label:"Measured output",data:[]}]}):undefined;
  let closePlot:(()=>void)|undefined;
  const resize=()=>graph?.setHeight(height());
  const observer=new MutationObserver(()=>{if(!box.isConnected||!pane.isConnected)stop();});
  let acquired=0,finished=false,archive:Record<string,string>|undefined,archiveSaved=false;
  const time:number[]=[],writes:number[]=[],input:number[]=[],output:number[]=[];
  const plotClock:number[]=[];
  try {
    if(!pane.isConnected)return;
    pane.querySelector("[data-sampled-operation]")?.remove();
    if(graph){
      box.append(graph.element);
      closePlot=openPydaqDialog({breadcrumb:["PYDAQ","System Identification","Data Collection"],
        modeless:true,headerRight:board,body:box,width:"960px",height:"560px",onClose:stop}).close;
      window.addEventListener("resize",resize);
    }else{
      pane.prepend(box);box.scrollIntoView({block:"nearest"});
    }
    observer.observe(document.body,{childList:true,subtree:true});
    while(!controller.signal.aborted && acquired<total){
      const end=Math.min(total,acquired+(acquired?Math.max(1,Math.round(.033/period)):1));
      if(!await sampleClock([first+(end-1)*period],origin,controller.signal,()=>{}))return;
      const due=Math.min(total,1+Math.floor(((performance.now()-origin)/1000-first)/period));
      if(due<=acquired)continue;
      const frame=await ctx.runtime.engineCall("recording_next",{session,count:Math.min(256,due-acquired)});
      acquired=frame.acquired;finished=frame.done;archive=frame.archive;
      if(controller.signal.aborted)return;
      progress.value=acquired;status.dataset.sampleCount=String(acquired);
      status.textContent=`${acquired} / ${total} samples · ${frame.time.at(-1).toFixed(3)} / ${cfg.session_duration.toFixed(3)} s`;
      if(graph||finalPlot){
        time.push(...frame.time);writes.push(...frame.write_time);input.push(...frame.u);output.push(...frame.y);
        if(graph){
          // Paired reads start one sample after the first command. Include that
          // earlier point in the viewport as well as in the held input trace.
          if(first>0){
            if(!plotClock.length)plotClock.push(writes[0]);
            plotClock.push(...frame.time);
            graph.setSeriesData(plotClock,[input,output],undefined,undefined,[writes,time]);
          }else graph.setSeriesData(time,[input,output]);
        }
      }
      if(finished){
        if(!await sampleClock([cfg.session_duration],origin,controller.signal,()=>{}))return;
        if(archive){
          archiveSaved=true;
          ctx.state.artifacts=archive;
          await downloadZip("system_identification",archive);
        }
        if(finalPlot&&pane.isConnected&&!controller.signal.aborted){
          const closed=openIdentificationCollectionPlot(family,time,writes,input,output);
          if(kind==="pareto")await closed;
        }
        return frame.result;
      }
    }
  } finally {
    try{
      const save=savePartial&&pane.isConnected;
      const result=!finished?await ctx.runtime.engineCall("recording_stop",{session,archive_partial:save}).catch(error=>{
        if(save)throw error;
      }):undefined;
      if(result?.artifacts){
        ctx.state.artifacts=result.artifacts;
        await downloadZip("system_identification_incomplete",result.artifacts);
      }else if(save&&archive&&!archiveSaved&&controller.signal.aborted){
        ctx.state.artifacts=archive;
        await downloadZip("system_identification",archive);
      }
    }finally{observer.disconnect();window.removeEventListener("resize",resize);closePlot?.();graph?.destroy();box.remove();}
  }
}
