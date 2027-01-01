import {sampleClock} from "../utils/stream_plot";
import type {ViewContext} from "../views/context";

export type OutputHeader={session:number;total:number;period:number;first:number;quantized?:boolean[]};
type ClockFrame={acquired:number;done:boolean;time:number[];result?:any};
type Operation={next:string;stop:string;retainOnError?:boolean};
const output:Operation={next:"output_next",stop:"output_stop"};
export type OutputFrame=ClockFrame & {time_channels:Record<string,number[]>;applied:number[];applied_channels:Record<string,number[]>;
  measured:Record<string,number[]>;states:number[][]};

/** Publish only the records that the virtual output has actually written by the device deadline. */
export async function driveOutput<Frame extends ClockFrame=OutputFrame>(ctx:ViewContext,header:OutputHeader,duration:number,signal:AbortSignal,
    update:(frame:Frame)=>void,operation=output){
  const origin=performance.now();
  const {session,period,first,total}=header;
  let count=0,result,finished=false;
  try {
    while(!signal.aborted&&count<total){
      const deadline=first+(Math.min(total,count+(count?Math.max(1,Math.round(.032/period)):1))-1)*period;
      if(!await sampleClock([deadline],origin,signal,()=>{}))break;
      const due=Math.min(total,1+Math.floor(((performance.now()-origin)/1000-first)/period));
      if(due<=count)continue;
      let frame: Frame;
      try {
        frame=await ctx.runtime.engineCall<Frame>(operation.next,{session,count:Math.min(256,due-count)});
      } catch(cause) {
        if(!operation.retainOnError)throw cause;
        const error=cause instanceof Error?cause.message:String(cause);
        result=await ctx.runtime.engineCall(operation.stop,{session,error});
        finished=true;
        return {result,stopped:true,total,error};
      }
      count=frame.acquired;finished=frame.done;result=frame.result;
      if(!signal.aborted)update(frame);
    }
    if(finished)await sampleClock([duration],origin,signal,()=>{});
    else {result=await ctx.runtime.engineCall(operation.stop,{session});finished=true;}
    return {result,stopped:signal.aborted,total,error:undefined};
  } finally{
    if(!finished)await ctx.runtime.engineCall(operation.stop,{session}).catch(()=>{});
  }
}

export async function deferredOutput(pane:HTMLElement,ctx:ViewContext,title:string,header:OutputHeader,duration:number,operation=output){
  const box=document.createElement("section"),controller=new AbortController();
  box.className="pydaq-section";box.dataset.sampledOperation="";
  box.innerHTML='<strong></strong> <span role="status" data-sample-count="0"></span> <progress></progress> <button class="pydaq-btn" type="button" data-sample-stop>Stop</button>';
  box.querySelector("strong")!.textContent=title;box.querySelector("button")!.onclick=()=>controller.abort();
  const bar=box.querySelector("progress")!,status=box.querySelector<HTMLElement>("[data-sample-count]")!;
  bar.max=header.total;
  const observer=new MutationObserver(()=>{if(!box.isConnected)controller.abort();});
  try{
    if(!pane.isConnected)controller.abort();
    else {pane.prepend(box);box.scrollIntoView({block:"nearest"});observer.observe(document.body,{subtree:true,childList:true});}
    return await driveOutput(ctx,header,duration,controller.signal,frame=>{
      bar.value=frame.acquired;status.dataset.sampleCount=String(frame.acquired);
      status.textContent=`${frame.acquired} / ${header.total} samples · ${frame.time.at(-1)!.toFixed(3)} / ${duration.toFixed(3)} s`;
    },operation);
  } finally{observer.disconnect();box.remove();}
}
