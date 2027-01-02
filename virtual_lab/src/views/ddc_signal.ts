import { numericValue } from "../utils/decimal";
import { openPydaqDialog } from "../components/modal";

export interface CyclePrbs {
  auto: boolean; bits:number; seed:number; hold:number; low:number; high:number;
}

export function editCyclePrbs(values:CyclePrbs, bounds:number[], arduino:boolean, onChange:()=>void) {
  const body=document.createElement("div");
  body.className="ddc-prbs";
  body.innerHTML='<label><input type="checkbox" data-auto> Auto-design PRBS</label>'+
    '<p>PYDAQ will run a brief step test when you start collection and configure Bits and Tb_var automatically.</p>';
  const auto=body.querySelector<HTMLInputElement>("[data-auto]")!;
  auto.checked=values.auto;
  const fields=[
    ["bits","PRBS bits",3,23,1],["seed","Seed",1,2147483647,1],
    ["hold","Samples per bit",1,1000000,1],
    ["low","Low level (V)",bounds[0],bounds[1],"any"],["high","High level (V)",bounds[0],bounds[1],"any"],
  ] as const;
  const inputs=fields.map(([key,label,min,max,step])=>{
    const row=document.createElement("label"); row.className="pydaq-row"; row.textContent=label;
    const input=document.createElement("input"); input.type=step===1?"number":"text";
    if(step==="any") input.inputMode="decimal";
    input.min=String(min); input.max=String(max);
    input.step=String(step); input.value=String(values[key]); input.className="pydaq-input";
    row.append(input);body.append(row); return input;
  });
  const output=document.createElement("output");body.append(output);
  const {dialog}=openPydaqDialog({breadcrumb:["NCbT","Configure PRBS"],body,width:"420px",actions:[
    {label:"Close",primary:true,attr:"data-ncbt-prbs-close",onClick:c=>{onChange();c();}},
  ]});
  const refresh=()=>{
    values.auto=auto.checked; body.querySelector("p")!.hidden=!values.auto;
    inputs[0].disabled=inputs[2].disabled=values.auto;
    const legal=inputs.every(e=>e.validity.valid && Number.isFinite(numericValue(e))) && numericValue(inputs[3])<numericValue(inputs[4]);
    if(legal) fields.forEach(([key],i)=>{values[key]=numericValue(inputs[i]);});
    output.textContent=legal ? (arduino ? "PWM: "+[values.low,values.high].map(v=>Math.round(v*255/5)).join(" → ")+" counts" : "") :
      "The two PRBS levels must be distinct and within the control limits.";
    dialog.querySelector<HTMLButtonElement>("[data-ncbt-prbs-close]")!.disabled=!legal;
  };
  body.oninput=refresh;refresh();
}
