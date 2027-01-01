import { escapeHtml } from "../utils/math";

// The desktop thumbnail displays the command held over each interval, including the final hold.
export function heldSignalPreview(rows:number[][], digital:boolean, label:string, rawMin:number, rawMax:number) {
  const even=(n:number)=>n%1===.5 ? 2*Math.round(n/2) : Math.round(n);
  const effective=(v:number)=>digital ? even(Math.min(5,Math.max(0,v))*255/5)*5/255 : v;
  const fmt=(v:number)=>String(Number(v.toPrecision(3)));
  const binary=digital && rows.every(row=>row.every(v=>v===0 || v===5));
  const span=digital ? 5 : rawMax-rawMin, low=digital ? 0 : rawMin;
  const title=label+": "+rows.length+" samples"+(digital ? (binary ? " · digital 0/5 V" :
    " · "+fmt(effective(rawMin))+"–"+fmt(effective(rawMax))+" V · PWM (0–255)") : ", "+fmt(rawMin)+" to "+fmt(rawMax)+" V");
  const count=Math.min(rows.length,292);
  const indexes=Array.from({length:count},(_,i)=>count===1?0:even(i*(rows.length-1)/(count-1)));
  const colors=["#005452","#16325F","#8A5A00","#7A2E5C"];
  const paths=rows[0].slice(0,colors.length).map((_,j)=>{
    const y=(i:number)=>span ? +(54-18*(2*(effective(rows[i][j])-low)/span-1)).toFixed(3) : 54;
    const steps=indexes.slice(1).map(i=>"H"+ +(14+292*i/rows.length).toFixed(3)+" V"+y(i)).join(" ");
    return '<path stroke="'+colors[j]+'" stroke-width="2" fill="none" d="M14 '+y(0)+' '+steps+' H306"/>';
  }).join("");
  return '<svg xmlns="http://www.w3.org/2000/svg" role="img" aria-label="'+escapeHtml(title)+
    '" width="320" height="90" viewBox="0 0 320 90"><rect width="320" height="90" fill="#d0dfe9"/>'+
    '<text x="12" y="20" fill="#16325f" font-size="13">'+escapeHtml(title)+'</text>'+paths+'</svg>';
}
