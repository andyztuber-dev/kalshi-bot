import {useState} from 'react'
import {useQuery} from '@tanstack/react-query'
import {motorNames} from './hourlyPerformance'

type Metric={n:number;hits:number;accuracy:number|null;brier:number|null}
type Pair={n:number;challenger_hits:number;motor_hits:number;challenger_brier:number|null;motor_brier:number|null}
type Evidence={challenger:Metric;catboost:Metric;logistic:Metric;v5_same_openings:Metric;flow_available:number;book_available:number;pairs:Record<string,Pair>}
type Call={start:number;end:number;made:number;score:number;actual:number|null;flow:boolean;book:boolean;regime?:number|null}
type Report={
  status:string;server_at:number;recorded?:number;pending?:number;unconfirmed?:number;live?:Call|null;stats?:Metric;
  fit?:{status:string;n?:number;minimum?:number;train_n?:number;train_flow?:number;train_book?:number;test?:Evidence;catboost_weight?:number;logistic_weight?:number};
  pairs?:Record<string,Pair>;components?:Record<string,Metric>;history?:Call[]
}
export function useMicrostructure(enabled=true){
  return useQuery({queryKey:['microstructure-v1'],enabled,queryFn:async():Promise<Report>=>{
    const r=await fetch('/api/v5/microstructure',{cache:'no-store',signal:AbortSignal.timeout(10000)})
    if(!r.ok)throw Error('Informe no disponible')
    return r.json()
  },refetchInterval:15000,retry:1})
}
const pct=(a:number,b:number)=>b?(100*a/b).toFixed(2)+' %':'—'
const brier=(n:number|null)=>typeof n==='number'?n.toFixed(4):'—'
const names:Record<string,string>={...motorNames,original:'Selector horario',weighted:'Selector 70/20/10',historical:'Selector histórico 100 %',v7_test:'V7 alternativa'}
export default function MicrostructurePanel({data,now,error}:{data?:Report;now:number;error:boolean}){
  const [mode,setMode]=useState<'live'|'test'>('live')
  const current=!error&&data?.live&&data.live.start<=now&&now<data.live.end&&data.live.made<=now?data.live:null
  const evidence=data?.fit?.test
  const pairs=mode==='live'?data?.pairs:evidence?.pairs
  const metrics=mode==='live'?data?.stats:evidence?.challenger
  const rows=Object.entries(pairs??{}).sort((a,b)=>b[1].n-a[1].n||a[0].localeCompare(b[0]))
  const report=data?.fit
  return <section className="pro-card" aria-label="Motor híbrido de microestructura">
    <div className="pro-card-head"><h2>Microestructura + volatilidad · V8 experimental</h2><small>No vota · Coinbase 15 min</small></div>
    <div className="pro-fixed-section">
      <strong className={current?(current.score>=.5?'pro-up':'pro-down'):'pro-neutral'}>{current?(current.score>=.5?'↑ SUBE':'↓ BAJA'):'SIN SEÑAL VIGENTE'}</strong>
      <small>{current?'Resultado fijo · SUBE '+pct(current.score,1)+' · BAJA '+pct(1-current.score,1):error?'Informe no disponible':report?.status==='collecting'?'Reuniendo historial: '+(report.n??0)+' / '+(report.minimum??240):'Esperando apertura y modelo entrenado'}</small>
      {current&&<small>Flujo real: {current.flow?'disponible':'ausente · usa señales disponibles'} · Libro: {current.book?'disponible':'ausente'} · Fijado en {(current.made-current.start).toFixed(1)} s</small>}
      <small>CatBoost + regresión logística; entradas de XGBoost, LightGBM y flujo/volatilidad. No altera otros motores.</small>
    </div>
    <div className="pro-day-tabs"><button type="button" aria-pressed={mode==='live'} onClick={()=>setMode('live')}>Prospectivo</button><button type="button" aria-pressed={mode==='test'} onClick={()=>setMode('test')}>Prueba histórica</button></div>
    <div className="pro-history-stat"><div><small>Aciertos</small><b className="pro-up">{metrics?.hits??'—'}</b></div><div><small>Errores</small><b className="pro-down">{metrics?metrics.n-metrics.hits:'—'}</b></div><div><small>Precisión</small><b>{metrics?pct(metrics.hits,metrics.n):'—'}</b></div></div>
    <p>{mode==='live'?`Últimos 30 días · ${data?.recorded??0} señales guardadas · ${data?.pending??0} pendientes · ${data?.unconfirmed??0} cierres no confirmados.`:
      evidence?`Prueba cronológica reservada · ${report?.train_n??0} para entrenamiento · flujo real en ${evidence.flow_available}/${evidence.challenger.n} pruebas · libro en ${evidence.book_available}/${evidence.challenger.n}.`:'Prueba histórica aún no disponible.'}</p>
    <small>Brier: {brier(metrics?.brier??null)} (menor es mejor). {mode==='test'?'Resultados retrospectivos, no prospectivos.':'Solo señales emitidas en tiempo real.'}</small>
    <div style={{overflowX:'auto',marginTop:12}}>
      <table style={{width:'100%',fontSize:12,textAlign:'right',borderCollapse:'collapse'}}>
        <thead><tr><th style={{textAlign:'left'}}>Motor comparado</th><th>Comunes</th><th>V8</th><th>Motor</th><th>Brier V8 / motor</th></tr></thead>
        <tbody>{rows.map(([key,r])=><tr key={key} style={{borderTop:'1px solid #263344'}}>
          <th style={{textAlign:'left',padding:'7px 4px'}}>{names[key]??key}</th><td>{r.n}</td><td>{pct(r.challenger_hits,r.n)}</td><td>{pct(r.motor_hits,r.n)}</td><td>{brier(r.challenger_brier)} / {brier(r.motor_brier)}</td>
        </tr>)}</tbody>
      </table>
    </div>
    <p>Comparación por pares sobre los mismos intervalos, precio inicial y cierre Coinbase. Muestras diferentes no se ordenan como si fueran equivalentes. Sin órdenes ni garantía de ventaja.</p>
    {!!data?.history?.length&&<details><summary>Últimas señales guardadas</summary><div className="pro-history">
      {data.history.map(r=><span key={r.start} title={new Date(r.start*1000).toLocaleString()+' · '+(r.actual===null?'Pendiente':(r.score>=.5)===Boolean(r.actual)?'Acierto':'Error')} className={r.actual===null?'':(r.score>=.5)===Boolean(r.actual)?'hit':'miss'}>{r.actual===null?'·':(r.score>=.5)===Boolean(r.actual)?'✓':'×'}</span>)}
    </div></details>}
  </section>
}
