import { numericValue } from "../utils/decimal";
import { escapeHtml } from "../utils/math";
import type { Design } from "./ddc_settings";

export function modelExpression(name:string,num:number[],den:number[]):string{
  const poly=(p:number[])=>{
    const terms=p.flatMap((c,i)=>{
      if(!Number.isFinite(c) || !c)return [];
      const power=i?"z⁻"+String(i).replace(/[0-9]/g,x=>"⁰¹²³⁴⁵⁶⁷⁸⁹"[+x]):"";
      return [(c<0?"−":"+")+(i && Math.abs(c)===1?"":Math.abs(c))+power];
    });
    return terms.length ? terms.map((term,i)=>i ? " "+term[0]+" "+term.slice(1) : term.replace(/^\+/,"")).join("") : "0";
  };
  return `${name}(z) = (${poly(num)}) / (${poly(den)})`;
}

export function mountDesignFields(plant:HTMLElement|null, design:HTMLElement, state:Design, onValid:(msg:string)=>void) {
  const shape = { rows:state.beta.length, num:Math.max(...state.beta.map(r=>r[0].length)), den:Math.max(...state.beta.map(r=>r[1].length)) };
  type Key = "plantNum"|"plantDen"|"numM"|"denM";
  const size=(name:string,label:string,value:number)=>`<label>${label}<input aria-label="${label}" data-size-key="${name}" type="number" min="1" max="50" value="${value}"></label>`;
  const betaDraft = state.beta.map(pair => pair.map(row => row.map(value => ({
    text: Number.isFinite(value) ? String(value) : "", value,
  }))));
  const syncBeta = () => {
    // The released editor omits blank tails and fills blank interior cells with
    // zero. An entered but invalid value is neither blank nor a valid zero.
    state.beta = betaDraft.map(pair => pair.map(row => {
      let count = row.length;
      while (count > 0 && !row[count - 1]?.text.trim()) count--;
      return Array.from({length: count}, (_, i) => row[i]?.text.trim() ? row[i].value : 0);
    }));
  };
  const cell=(name:string,i:number,value:string,key:string)=>`<td><input type="text" inputmode="decimal" step="any" aria-label="${name} coefficient ${i}" data-value-key="${key}" value="${escapeHtml(value)}"></td>`;
  const vector=(key:Key,label:string)=>`<section><strong>${label}</strong>${size(key,label+" size",state[key].length)}
    <table><thead><tr>${state[key].map((_,i)=>`<th>${i}</th>`).join("")}</tr></thead>
    <tbody><tr>${state[key].map((v,i)=>cell(label,i,Number.isFinite(v)?String(v):"",key+":"+i)).join("")}</tr></tbody></table></section>`;
  const basis=(label:string,width:number,index:number,prefix:string)=>`<strong>${label} coefficients</strong><table data-coefficients="${label.toLowerCase()}"><thead><tr><th></th>${Array.from({length:width},(_,i)=>`<th>${prefix}${i}</th>`).join("")}</tr></thead><tbody>${betaDraft.map((row,r)=>`<tr><th>beta ${r+1}</th>${Array.from({length:width},(_,i)=>cell("β"+(r+1)+" "+label,i,row[index][i]?.text??"",`beta:${r}:${index}:${i}`)).join("")}</tr>`).join("")}</tbody></table>`;
  const valid=()=>{
    let error="";
    for(const v of [...(plant?[state.plantNum,state.plantDen]:[]),state.numM,state.denM,...state.beta.flat()]){
      if(!v.length || v.some(x=>!Number.isFinite(x)))error="Complete all coefficient fields.";
    }
    if((plant && state.plantDen[0]===0)||state.denM[0]===0 || state.beta.some(row=>row[1][0]===0))error="A denominator cannot start with zero.";
    if(!Number.isInteger(state.l) || state.l<1)error="Enter a positive instrument length.";
    onValid(error);
  };
  const draw=()=>{
    if(plant)plant.innerHTML='<b>Plant coefficients</b><div class="ncbt-vector-pair">'+vector("plantNum","Plant numerator")+vector("plantDen","Plant denominator")+'</div>';
    design.innerHTML='<b>Reference model M(z)</b><div class="ncbt-vector-pair">'+vector("numM","Reference numerator")+vector("denM","Reference denominator")+'</div><b>Controller basis β</b>'+
      '<div class="ncbt-dimensions">'+size("rows","Basis functions:",shape.rows)+size("num","Numerator size:",shape.num)+size("den","Denominator size:",shape.den)+'</div>'+
      basis("Numerator",shape.num,0,"b")+basis("Denominator",shape.den,1,"a")+`<label>Instrument length <input data-inline-instrument type="number" min="1" value="${state.l}"></label>`;
    for(const host of [plant,design]){
      if(!host)continue;
      host.querySelectorAll<HTMLInputElement>("[data-size-key]").forEach(el=>{el.oninput=()=>{
        if(!el.checkValidity() || !el.value)return;
        const n=numericValue(el),key=el.dataset.sizeKey!;
        if(key==="rows"){
          while(betaDraft.length<n)betaDraft.push([[],[]]);
          shape.rows=betaDraft.length=n;
          syncBeta();
        }else if(key==="den"||key==="num"){
          shape[key]=n;for(const row of betaDraft)row[key==="den"?1:0].splice(n);
          syncBeta();
        }else{
          const row=state[key as Key]; while(row.length<n)row.push(NaN);row.length=n;
        }
        draw();valid();
      };});
      host.querySelectorAll<HTMLInputElement>("[data-value-key]").forEach(el=>{el.oninput=()=>{
        const [key,i,j,k]=el.dataset.valueKey!.split(":");
        if(key==="beta"){
          betaDraft[+i][+j][+k] = { text: el.value, value: numericValue(el) };
          syncBeta();
        }else state[key as Key][+i]=numericValue(el);
        valid();
      };});
    }
    const l=design.querySelector<HTMLInputElement>("[data-inline-instrument]")!;
    l.oninput=()=>{state.l=l.valueAsNumber;valid();};
  };
  draw();valid();
}
