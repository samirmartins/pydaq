import type { AppState } from "../state";
import { arduinoMinScanUs } from "./boards_fast";

// Same virtual scan policy as virtual_lab.sim_web.scan_clock, including the native NI fallback.
export function channelClock(times:number[], channels:string[], state:AppState, ts:number,
                             outputs:string[]=[], pwm=false) {
  let period=ts, spacing=0, model="virtual-scan-clock";
  let note="No measured NI conversion rate; channels share the simulated scan timestamp.";
  const order=channels.slice();
  if (state.boardFamily==="arduino") {
    order.sort((a,b)=>Number(a.slice(1))-Number(b.slice(1)));
    const mega=state.device.includes("Mega"), width=order.length, us=Math.round(ts*1e6);
    if (!width || width>6 || us<arduinoMinScanUs(state.adcProfile,width))
      throw Error("Choose one to six inputs and a period supported by the ADC profile.");
    const timers=mega?["D11","D12"]:["D9","D10"];
    const wireUs=(22+4*width)*20;
    const floor=Math.max(Math.ceil(1.5*Math.max(wireUs,56*width)), mega?2*wireUs:[900,1000,1100,1200,1500,1500][width-1]);
    const fast=outputs.length ? us<=10000 && outputs.length<=12 && !(pwm && outputs.some(a=>timers.includes(a.split(" ")[0]))) : width===1 || us<floor;
    const legacy=state.boardFault==="legacy_firmware";
    if (legacy && state.adcProfile==="performance") throw Error("Upload PYDAQ4 firmware to enable the performance ADC profile.");
    const raw=us/width, slot=Math.max(arduinoMinScanUs(state.adcProfile,1),raw%1===.5?2*Math.round(raw/2):Math.round(raw));
    if (fast && !legacy && slot<=32768 && slot*width<=65535) {
      if (Math.abs(slot*width-us)>Math.max(.5,.01*us)) throw Error("Choose an integral ADC slot per channel.");
      model="virtual-timer-slots"; spacing=slot; period=slot*width/1e6;
      note="Equal-slot PYDAQ4 timer scan; nominal board tick is one microsecond.";
    } else if (legacy) {
      model="virtual-legacy-fixture"; spacing=60;
      note="The virtual PYDAQ3 fixture models 60 us conversion spacing; not a hardware measurement.";
    } else {
      model="virtual-sequential-adc"; spacing=arduinoMinScanUs(state.adcProfile,1);
      note="Sequential ADC conversion spacing is modeled from the selected profile, not measured.";
    }
  }
  const timeChannels=Object.fromEntries(channels.map(ch=>[ch,times.map(t=>t*(period/ts)+order.indexOf(ch)*spacing/1e6)]));
  return {timeChannels,info:{clock_model:model,clock_assumption:note,channel_spacing_us:spacing,programmed_period_s:period}};
}
