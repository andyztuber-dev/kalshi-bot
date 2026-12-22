export type HourlyStats={n:number;hits:number}
export type HourlyIndividual={timezone:string;models:Record<string,{n:number;hits:number;hours:Record<string,HourlyStats>}>}

const hourFormat=new Intl.DateTimeFormat('en-US',{timeZone:'America/Chicago',hour:'2-digit',hourCycle:'h23'})
export const hourKey=(now:number)=>hourFormat.format(new Date(now*1000))
export const hourLabel=(hour:string)=>hour+':00 – '+String((Number(hour)+1)%24).padStart(2,'0')+':00'
export function hourlyRanking(data:HourlyIndividual|undefined,hour:string,raw=false){
  if(data?.timezone!=='America/Chicago')return []
  return Object.entries(data.models??{}).flatMap(([id,model])=>{
    const s=model?.hours?.[hour]
    if(!s||!Number.isSafeInteger(s.n)||!Number.isSafeInteger(s.hits)||s.n<=0||s.hits<0||s.hits>s.n)return []
    const precision=s.hits/s.n
    const z=1.96,n=s.n
    const lower=(precision+z*z/(2*n)-z*Math.sqrt(precision*(1-precision)/n+z*z/(4*n*n)))/(1+z*z/n)
    return [{id,n,hits:s.hits,precision,order:raw?precision:lower}]
  }).sort((a,b)=>b.order-a.order||b.n-a.n||a.id.localeCompare(b.id))
}

// Descriptive leaders only: small samples remain visible in the detailed table.
export const hourlyLeaders=(ranking:ReturnType<typeof hourlyRanking>)=>ranking.filter(r=>r.n>=4).slice(0,3)

export const motorNames:Record<string,string>={v6_bal:'V6 equilibrado',transformer_bal:'Transformer equilibrado',v5:'V5 principal',v6:'V6 Coinbase',transformer:'V6 · Transformer',hybrid:'Híbrido Coinbase',adaptive:'Consenso adaptativo',hybrid_adaptive:'Híbrido adaptativo',blend:'V5 + Híbrido 50/50',tcn:'TCN',lstm:'LSTM',xgb:'XGBoost',pressure:'Presión por volumen',depth:'DeepLOB',regime_candidate:'V6 Régimen',cat:'CatBoost',mix:'30 y 365 días',backup:'V5 respaldo',three:'3 motores',four:'4 motores',five:'5 con DeepLOB',flow:'Flujo de órdenes'}


export const sampleConfidence=(n:number)=>n<20?'Muy baja':n<50?'Baja':n<100?'Moderada':n<300?'Mayor':'Muestra amplia'
