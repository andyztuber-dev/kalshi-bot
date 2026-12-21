import {useMemo} from 'react'
import {hourKey,hourLabel,hourlyRanking,hourlyLeaders,type HourlyIndividual} from './hourlyPerformance'
import './hourly-performance.css'

import {motorNames as names} from './hourlyPerformance'
const pct=(p:number)=>(p*100).toFixed(1)+' %'
export default function HourlyPerformance({now,data,fresh}:{now:number;data?:HourlyIndividual;fresh:boolean}){
  const hour=hourKey(now)
  const ranking=useMemo(()=>hourlyRanking(data,hour),[data,hour])
  const leaders=hourlyLeaders(ranking)
  const best=leaders[0]
  return <section className="pro-hourly" aria-label="Rendimiento histórico por horario">
    <div className="pro-hourly-heading"><h2>RENDIMIENTO POR HORARIO</h2><span>{hourLabel(hour)} <small>Chicago</small></span></div>
    {!fresh&&<p role="status" className="pro-hourly-muted">Reconectando · últimos registros disponibles</p>}
    <div className="pro-hourly-best pro-hourly-top">
      <h3>Mejores motores · {hourLabel(hour)}</h3>
      <small>Historial acumulado · mínimo 4 predicciones cerradas</small>
      {leaders.length?leaders.map((r,i)=><div key={r.id} className="pro-hourly-top-row">
        <span className="pro-hourly-rank" aria-label={'Puesto '+(i+1)}>{['🥇','🥈','🥉'][i]}</span>
        <div className="pro-hourly-top-content"><b>{names[r.id]??r.id}</b><small>{r.hits}/{r.n} aciertos · {r.n-r.hits} errores</small><div className="pro-hourly-meter" aria-hidden="true"><i style={{width:(r.precision*100)+'%'}}/></div></div>
        <strong>{pct(r.precision)}</strong>
      </div>):<p>Sin muestra suficiente para destacar motores.</p>}
      {leaders.length>0&&leaders.length<3&&<small>Solo {leaders.length} de 3 motores con muestra mínima.</small>}
    </div>
    {ranking.length>0?<table><thead><tr><th>Motor</th><th>Aciertos</th><th>Precisión</th></tr></thead><tbody>{ranking.slice(0,5).map(r=><tr key={r.id} className={r.id===best?.id?'pro-hourly-leader':undefined}><td>{names[r.id]??r.id}{r.n<4&&<small> · muestra corta</small>}</td><td>{r.hits}/{r.n}</td><td>{pct(r.precision)}</td></tr>)}</tbody></table>:<p className="pro-hourly-muted">Aún no hay cierres registrados en esta hora.</p>}
    <p className="pro-hourly-muted">Historial desde el inicio de cada motor · muestras distintas. Precisión observada, no garantía. Se actualiza cada 5 s con el estado del sistema.</p>
  </section>
}
