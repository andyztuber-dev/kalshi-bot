import { useQuery } from '@tanstack/react-query'
import './coinbase-recovery.css'

export type Coverage = {
  through:number, last_close:number|null, consecutive:number,
  source:'advanced'|'exchange'|'both', hybrid_need:number, v5_need:number,
  hybrid_at:number|null, v5_at:number|null
}

type Health = {status:string, server_at:number, updated:number, coverage?:Coverage}
const time = (t:number) => new Date(t*1000).toLocaleTimeString('es-US',
  {hour:'2-digit',minute:'2-digit',hour12:true})
export const recentCoverage = (data:Health, now:number) => {
  const c=data.coverage
  return data.status==='ok' && now-data.updated<25 && c && now-c.through<105 ? c : null
}

export function Recovery({data,now,compact=false}:{data:Coverage,now:number,compact?:boolean}){
  const n=data.consecutive
  const lines:[string,number,number|null][]=[['Híbrido',data.hybrid_need,data.hybrid_at],['V5',data.v5_need,data.v5_at]]
  if(n>=data.v5_need || (compact && n>=data.hybrid_need)) return null
  return <div className="cb-repair" role="status">
    <strong>{n?'Recuperando historial de Coinbase':'Esperando un cierre válido de Coinbase'}</strong>
    <div>{n?'Minutos consecutivos con operaciones confirmadas.':'Falta la última vela de un minuto. Se consultan las dos fuentes de Coinbase.'}</div>
    {lines.slice(0,compact?1:2).map(([name,need,eta])=><div key={name}>
      <div className="cb-line"><b>{name} · {Math.min(need,n)} / {need}</b>
        <span>{n>=need?'Historial listo':eta&&eta>now?'Desde las '+time(eta):'En espera'}</span></div>
      <progress aria-label={'Minutos confirmados para '+name} max={need} value={Math.min(need,n)}/>
    </div>)}
    <div>{data.last_close?'Último cierre a las '+time(data.last_close)+' · ':''}
      {n?'Hora estimada si los datos siguen llegando.':'El sistema reintenta automáticamente.'}</div>
  </div>
}

// The hybrid remains independent. The worker only supplies the shared data-health report.
export function HybridRecovery(){
  const {data,isError,dataUpdatedAt}=useQuery<Health>({
    queryKey:['coinbase-coverage'],
    queryFn:async()=>{
      const r=await fetch('/api/v5/status',{cache:'no-store'})
      if(!r.ok) throw new Error('Coinbase status unavailable')
      return r.json()
    },
    refetchInterval:10000,retry:false,refetchOnWindowFocus:'always'
  })
  if(isError||!data) return null
  const now=data.server_at+Math.max(0,Date.now()-dataUpdatedAt)/1000
  const c=recentCoverage(data,now)
  return c?<Recovery data={c} now={now} compact/>:null
}
