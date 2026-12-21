export type HourlyStats={n:number;hits:number}
export type HourlyIndividual={timezone:string;models:Record<string,{n:number;hits:number;hours:Record<string,HourlyStats>}>}

const hourFormat=new Intl.DateTimeFormat('en-US',{timeZone:'America/Chicago',hour:'2-digit',hourCycle:'h23'})
export const hourKey=(now:number)=>hourFormat.format(new Date(now*1000))
export const hourLabel=(hour:string)=>hour+':00 – '+String((Number(hour)+1)%24).padStart(2,'0')+':00'
export function hourlyRanking(data:HourlyIndividual|undefined,hour:string){
  if(data?.timezone!=='America/Chicago')return []
  return Object.entries(data.models??{}).flatMap(([id,model])=>{
    const s=model?.hours?.[hour]
    if(!s||!Number.isSafeInteger(s.n)||!Number.isSafeInteger(s.hits)||s.n<=0||s.hits<0||s.hits>s.n)return []
    return [{id,n:s.n,hits:s.hits,precision:s.hits/s.n}]
  }).sort((a,b)=>b.precision-a.precision||b.n-a.n||a.id.localeCompare(b.id))
}

// Descriptive leaders only: small samples remain visible in the detailed table.
export const hourlyLeaders=(ranking:ReturnType<typeof hourlyRanking>)=>ranking.filter(r=>r.n>=4).slice(0,3)
