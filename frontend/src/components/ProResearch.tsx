import {useQuery} from '@tanstack/react-query'
import {motorNames,type HourlyIndividual} from './hourlyPerformance'

export type Mode='next'|'a'|'b'|'c'
export const settings={
 next:{name:'Pro 2:49',seconds:169},a:{name:'V9-A',seconds:300},b:{name:'V9-B',seconds:600},c:{name:'V9-C',seconds:780}
}
export const labels:Record<string,string>={...motorNames,original:'Selector horario original',weighted:'Selector 70/20/10',historical:'Histórico 100 % por hora',v7:'V7 adaptativo',v7_test:'V7 · Prueba',v8:'V8 · Microestructura',v9:'V9'}
type Decision={t:number;made:number;price:number;ref:number;scores:Record<string,number>;reason?:string;picks:Record<string,{model:string;score:number}>}
type Group={n:number;original:number;weighted:number;historical:number;v7:number}
type Report={server:number;updated:number;live:Decision|null;hourly:HourlyIndividual;groups:{old:Group;all:Group;trial:Group};history:{t:number;signals:Record<string,{signal:number;actual:number}>}[];comparison:Record<string,{n:number;hits:number;base:number}>}
export function useResearch(mode?:Mode){
 return useQuery({queryKey:['btc-pro-view',mode??'off'],enabled:!!mode,queryFn:async():Promise<Report>=>{
  const r=await fetch('/api/lab/pro-view/'+mode+'/status',{cache:'no-store',signal:AbortSignal.timeout(9000)})
  if(!r.ok)throw Error()
  return r.json()
 },refetchInterval:q=>mode&&Math.abs((q.state.data?.server??0)%900-settings[mode].seconds)<6?900:4000,retry:1})
}
const ids=['weighted','original','historical','v7','v9']
export function researchRows(mode:Mode,data?:Report,live?:Decision|null){
 const keys=new Set([...ids,...Object.keys(labels),...Object.keys(data?.hourly.models??{}),...Object.keys(live?.scores??{})])
 if(mode!=='next')keys.delete('v8')
 return [...keys].map(id=>{
  const p=live?.picks[id]
  const score=p?.score??live?.scores[id]
  const side: 'SUBE'|'BAJA'|undefined=score==null?undefined:score>=.5?'SUBE':'BAJA'
  return {id,label:id==='v9'?(mode==='next'?'V9 · 2:49':settings[mode].name):labels[id]??id,side,
   up:id==='v9'||id==='backup'?undefined:score,stats:data?.hourly.models[id],
   hint:p&&p.model!==id?'Motor · '+(labels[p.model]??p.model):!side?'Sin señal':undefined}
 })
}
export function ResearchCards({mode,data,live,start,now}:{mode:Mode;data?:Report;live?:Decision|null;start:number;now:number}){
 const rows=researchRows(mode,data,live)
 return <>{ids.map(id=>{
  const r=rows.find(x=>x.id===id)!
  const s=r.stats
  return <div key={id} className="pro-fixed-section historical-signal">
   <h2>{r.label}</h2>
   <span>{id==='v9'&&mode!=='next'?live?.reason??'Filtro V9':r.hint??'Coinbase · señal fija'}</span>
   <strong className={r.side==='SUBE'?'pro-up':r.side?'pro-down':'pro-neutral'}>{r.side==='SUBE'?'↑ SUBE':r.side?'↓ BAJA':now<start+settings[mode].seconds+(mode==='next'?3:45)&&!live?'EN ESPERA':'SIN SEÑAL'}</strong>
   <small>{s?.n?s.hits+' aciertos · '+(s.n-s.hits)+' errores · '+(100*s.hits/s.n).toFixed(2)+' %':'Aún sin cierres propios'}</small>
  </div>
 })}</>
}
export function Pairs({data}:{data?:Report}){
 return <section className="pro-card selector-compare"><h2>Comparación con 70/20/10</h2><small>Cierres comunes de cada pareja · aciertos sobre total</small>
 <table><thead><tr><th>Modelo</th><th>Aciertos</th><th>70/20/10</th></tr></thead><tbody>
 {Object.entries(data?.comparison??{}).filter(([k])=>k!=='weighted').map(([k,s])=><tr key={k}><th>{labels[k]??k}</th><td>{s.hits}/{s.n}</td><td>{s.base}/{s.n}</td></tr>)}
 </tbody></table></section>
}
