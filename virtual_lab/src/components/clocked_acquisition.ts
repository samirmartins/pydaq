import type { ViewContext } from "../views/context";
import { observeBenchSupply } from "../utils/bench_supply";

type Config={ts:number;session_duration:number;channels:string[];u_bias:number;filter:unknown};
type Frame={acquired:number;done:boolean;time:number[];channels:Record<string,number[]>;time_channels:Record<string,number[]>;channels_filtered:Record<string,number[]>;result?:any};
type Header={session:number;total:number;period:number};

export async function clockAcquisition(ctx:ViewContext, cfg:Config, signal:AbortSignal,
    opened:(header:Header)=>void, update:(frame:Frame, header:Header)=>void) {
  const header=await ctx.runtime.engineCall<Header>("acquisition_start",cfg);
  const {session,total,period}=header;
  const origin=performance.now();
  const periodMs=period*1000;
  let bias=ctx.state.benchBiasV;
  const biasChanges: { first: number; voltage: number }[]=[];
  const stopWatching=observeBenchSupply(ctx.state,(voltage,when)=>{
    // A later supply change can affect only the first scan due at or after it.
    const first=Math.ceil((when-origin)/periodMs);
    const previous=biasChanges.at(-1);
    if (previous?.first===first) previous.voltage=voltage;
    else biasChanges.push({first,voltage});
  });
  const tick=()=>new Promise<void>(resolve=>{
    const id=window.setTimeout(finish,Math.max(1,Math.min(16,period*1000)));
    function finish(){window.clearTimeout(id);signal.removeEventListener("abort",finish);resolve();}
    signal.addEventListener("abort",finish,{once:true});
  });
  let acquired=0,finished=false,result;
  try {
    opened(header);
    while(!signal.aborted && acquired<total) {
      const due=Math.min(total,1+Math.floor((performance.now()-origin)/periodMs));
      if(due<=acquired){await tick();continue;}
      while (biasChanges.length && biasChanges[0].first<=acquired) bias=biasChanges.shift()!.voltage;
      const end=Math.min(due,biasChanges[0]?.first??total);
      const frame=await ctx.runtime.engineCall<Frame>("acquisition_next",{
        session,count:Math.min(256,end-acquired),u_bias:bias});
      acquired=frame.acquired;finished=frame.done;result=frame.result;
      if(!signal.aborted)update(frame,header);
    }
    while(!signal.aborted && performance.now()-origin<cfg.session_duration*1000)await tick();
    if(!finished){result=await ctx.runtime.engineCall("acquisition_stop",{session});finished=true;}
    return {result,stopped:signal.aborted,total};
  } finally {
    stopWatching();
    if(!finished)await ctx.runtime.engineCall("acquisition_stop",{session}).catch(()=>{});
  }
}

export async function deferredAdc(pane:HTMLElement, ctx:ViewContext, cfg:Config) {
  const box=document.createElement("section"),controller=new AbortController();
  box.className="pydaq-section";box.dataset.sampledOperation="";
  box.innerHTML='<strong>Data Acquisition</strong> <span role="status" data-sample-count="0"></span> <progress></progress> <button class="pydaq-btn" type="button" data-sample-stop>Stop</button>';
  box.querySelector("button")!.onclick=()=>controller.abort();
  const progress=box.querySelector("progress")!, status=box.querySelector<HTMLElement>("[data-sample-count]")!;
  const observer=new MutationObserver(()=>{if(!box.isConnected)controller.abort();});
  try {
    return await clockAcquisition(ctx,cfg,controller.signal,header=>{
      if(!pane.isConnected){controller.abort();return;}
      pane.prepend(box);box.scrollIntoView({block:"nearest"});
      observer.observe(document.body,{subtree:true,childList:true});
      progress.max=header.total;
    }, (frame,header)=>{
      progress.value=frame.acquired;status.dataset.sampleCount=String(frame.acquired);
      status.textContent=`${frame.acquired} / ${header.total} samples · ${frame.time.at(-1)!.toFixed(3)} / ${cfg.session_duration.toFixed(3)} s`;
    });
  } finally {observer.disconnect();box.remove();}
}
