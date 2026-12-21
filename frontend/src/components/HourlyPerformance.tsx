import {useMemo} from 'react'
import {hourKey,hourLabel,hourlyRanking,type HourlyIndividual} from './hourlyPerformance'
import './hourly-performance.css'

const names:Record<string,string>={v5:'V5 principal',v6:'V6 Coinbase',transformer:'V6 · Transformer',hybrid:'Híbrido Coinbase',adaptive:'Consenso adaptativo',hybrid_adaptive:'Híbrido adaptativo',blend:'V5 + Híbrido 50/50',tcn:'TCN',lstm:'LSTM',xgb:'XGBoost',pressure:'Presión por volumen',depth:'DeepLOB',regime_candidate:'V6 Régimen',cat:'CatBoost',mix:'Mixto',backup:'V5 respaldo',three:'Three',four:'Four',five:'Five',flow:'Flujo de órdenes'}
const pct=(p:number)=>(p*100).toFixed(1)+' %'
export default function HourlyPerformance({now,data,fresh}:{now:number;data?:HourlyIndividual;fresh:boolean}){
  const hour=hourKey(now)
  const ranking=useMemo(()=>hourlyRanking(data,hour),[data,hour])
  const best=ranking.find(r=>r.n>=4)
  return <section className="pro-hourly" aria-label="Rendimiento histórico por horario">
    <div className="pro-hourly-heading"><h2>RENDIMIENTO POR HORARIO</h2><span>{hourLabel(hour)} <small>Chicago</small></span></div>
    {!fresh&&<p role="status" className="pro-hourly-muted">Reconectando · últimos registros disponibles</p>}
    <div className="pro-hourly-best">
      <small>Mejor motor observado · mínimo 4 cierres</small>
      <div className="pro-hourly-best-line"><b>{best?names[best.id]??best.id:'Sin muestra suficiente'}</b><strong>{best?pct(best.precision):'—'}</strong></div>
      {best&&<span>{best.hits}/{best.n} aciertos · {best.n-best.hits} errores</span>}
    </div>
    {ranking.length>0?<table><thead><tr><th>Motor</th><th>Aciertos</th><th>Precisión</th></tr></thead><tbody>{ranking.slice(0,5).map(r=><tr key={r.id} className={r.id===best?.id?'pro-hourly-leader':undefined}><td>{names[r.id]??r.id}{r.n<4&&<small> · muestra corta</small>}</td><td>{r.hits}/{r.n}</td><td>{pct(r.precision)}</td></tr>)}</tbody></table>:<p className="pro-hourly-muted">Aún no hay cierres registrados en esta hora.</p>}
    <p className="pro-hourly-muted">Historial desde el inicio de cada motor · muestras distintas. Precisión observada, no garantía. Se actualiza cada 5 s con el estado del sistema.</p>
  </section>
}
