import {useMemo,useState} from 'react'
import {sampleConfidence,hourKey,hourlyRanking,type HourlyIndividual} from './hourlyPerformance'
import './hourly-day.css'

import {motorNames as names} from './hourlyPerformance'
export default function HourlyDay({now,data,fresh}:{now:number;data?:HourlyIndividual;fresh:boolean}){
  const current=hourKey(now)
  const [open,setOpen]=useState<string|null>(null)
  const hours=useMemo(()=>Array.from({length:24},(_,i)=>{
    const hour=String(i).padStart(2,'0')
    const rank=hourlyRanking(data,hour)
    return {hour,label:hour+'–'+String((i+1)%24).padStart(2,'0'),rank,best:rank.find(r=>r.n>=4)}
  }),[data])
  return <div className="pro-day">
    <div className="pro-day-caption"><span>24 horas · Chicago · Orden ajustado por muestra</span><span>{fresh?'Actualización automática':'Reconectando'}</span></div>
    <table className="pro-day-table">
      <thead><tr><th>Hora</th><th>Mejor motor</th><th>Pred.</th><th>Aciertos</th><th>Precisión</th></tr></thead>
      {hours.map(({hour,label,rank,best})=>{
        const expanded=open===hour
        return <tbody key={hour}>
          <tr className={hour===current?'pro-day-current':undefined}>
            <td><button aria-expanded={expanded} type="button" onClick={()=>setOpen(expanded?null:hour)} title={'Ver motores de '+label}>{label} <span aria-hidden="true">{expanded?'▾':'▸'}</span></button></td>
            <td>{best?names[best.id]??best.id:rank.length?'Muestra corta':'Sin datos'}{best&&<small style={{display:'block'}}>Confianza por muestra · {sampleConfidence(best.n)}</small>}</td>
            <td>{best?.n??'—'}</td><td>{best?.hits??'—'}</td><td className={best?'pro-day-precision':undefined}>{best?(best.precision*100).toFixed(1)+'%':'—'}</td>
          </tr>
          {expanded&&<tr className="pro-day-expanded"><td colSpan={5}>
            {rank.length?<table aria-label={'Todos los motores de '+label}><thead><tr><th>Motor</th><th>Pred.</th><th>Aciertos</th><th>Precisión</th></tr></thead><tbody>{rank.map(r=><tr key={r.id}><td>{names[r.id]??r.id}{r.n<4&&<small> · muestra corta</small>}<small> · {sampleConfidence(r.n)}</small></td><td>{r.n}</td><td>{r.hits}</td><td>{(r.precision*100).toFixed(1)}%</td></tr>)}</tbody></table>:<span>Sin predicciones cerradas en este horario.</span>}
          </td></tr>}
        </tbody>
      })}
    </table>
    <p>Predicciones cerradas del motor mostrado, desde su inicio. Mínimo 4 cierres para destacar un motor; pulsa la hora para ver todos. Muestras distintas: precisión observada, no garantía.</p>
  </div>
}
