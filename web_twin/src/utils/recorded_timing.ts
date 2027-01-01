/** Produce the release timing tables from confirmed, simulated write timestamps. */
export function signalTimingFiles(times: number[], requested: number, expected: number,
    board: string, device: string, channels: string[]) {
  const intervals=times.slice(1).map((value,i)=>value-times[i]);
  const sorted=[...intervals].sort((a,b)=>a-b);
  const pos=(sorted.length-1)*.99,index=Math.floor(pos);
  const p99=sorted.length?sorted[index]+(sorted[Math.ceil(pos)]-sorted[index])*(pos-index):0;
  const complete=times.length===expected;
  const increasing=intervals.every(delta=>delta>0);
  const timing={unit:"s",source:"simulation",requested_s:requested,samples:times.length,
    complete,regular:increasing&&intervals.every(delta=>Math.abs(delta-requested)<=Math.max(16e-6,.1*requested)),
    valid:complete&&times.length>0&&increasing,
    intervals_s:sorted.length?{min:sorted[0],max:sorted.at(-1),p99}:{},board,device,channels};
  const time=times.map(value=>value.toExponential(18).replace(/e([+-])(\d)$/, (_,sign,digit)=>`e${sign}0${digit}`)).join("\n")+"\n";
  return {"time.dat":time,"timing.json":JSON.stringify(timing,null,2)+"\n"};
}
