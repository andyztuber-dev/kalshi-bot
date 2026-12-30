import {labels} from './ProResearch'
import {useEffect,useState} from 'react'
import {useQuery} from '@tanstack/react-query'
import {hourLabel,motorNames} from './hourlyPerformance'
import './history-panel.css'

type Leader={model:string;hits:number;n:number;correct:number;closed:number;expected:number}
type Day={day:string;reconstructed:boolean;leaders:Record<string,Leader>}
type Signal={model:string;signal:number;actual:number|null}
type Slot={t:number;signals:Record<string,Signal>}
type Report={days:string[];selected?:Day;comparison?:Day;slots:Slot[];now:number}
const selectors={original:'Original',weighted:'70/20/10',historical:'Histórico',v7:'V7 adaptativo'}
const zone='America/Chicago'
const clock=new Intl.DateTimeFormat('es-ES',{timeZone:zone,hour:'2-digit',minute:'2-digit',hourCycle:'h23'})
const dateLabel=new Intl.DateTimeFormat('es-ES',{timeZone:zone,day:'2-digit',month:'short',year:'numeric'})
const dateText=(s:string)=>dateLabel.format(new Date(s+'T12:00:00Z'))
const time=(t:number)=>clock.format(t*1000)
const name=(id:string)=>labels[id]??id
const pct=(a:number,b:number)=>b?(100*a/b).toLocaleString('es-ES',{maximumFractionDigits:1})+' %':'—'
const hours=Array.from({length:24},(_,i)=>String(i).padStart(2,'0'))
const direction=(v?:number|null)=>v==null?'—':v?<b className="pro-up">↑ SUBE</b>:<b className="pro-down">↓ BAJA</b>
function Results({hits,n}:{hits:number;n:number}){
  return <span className="hp-results"><b className="pro-up">{hits} {hits===1?'acierto':'aciertos'}</b> · <b className="pro-down">{n-hits} {n-hits===1?'error':'errores'}</b></span>
}
function Daily({day,other,top,now}:{day:Day;other?:Day;top:boolean;now:number}){
  const leaders=day.leaders
  const ranked=Object.keys(leaders).sort((a,b)=>{
    const x=leaders[a],y=leaders[b]
    return y.hits/y.n-x.hits/x.n||y.n-x.n||a.localeCompare(b)
  })
  return <>
    <div className="hp-scroll"><table><thead><tr><th>Hora</th><th>Motor líder</th><th>Histórico al inicio</th><th>{other?dateText(other.day):'Día anterior'} · Misma hora</th><th>Resultado del día</th></tr></thead>
      <tbody>{(top?ranked.slice(0,5):hours).map(h=>{
        const a=leaders[h],b=other?.leaders[h]
        return <tr key={h}><th>{hourLabel(h)}</th><td>{a?name(a.model):'Sin líder'}</td>
          <td>{a?<><b className="pro-up">{pct(a.hits,a.n)}</b> · {a.hits}/{a.n}</>:'—'}</td>
          <td>{b?<>{name(b.model)} · {pct(b.hits,b.n)}<small>{b.hits}/{b.n} al inicio{b.closed?' · '+b.correct+'/'+b.closed+' ese día':''}</small></>:'Sin muestra'}</td>
          <td>{!a?'—':a.closed?<><Results hits={a.correct} n={a.closed}/><small>{pct(a.correct,a.closed)} · {a.closed}/{a.expected} cierres</small></>:day.day<dateLabelISO(now)||h<time(now).slice(0,2)?'Sin cierres':'Pendiente'}</td>
        </tr>
      })}</tbody></table></div>
    {!ranked.length&&<p>Ningún motor tenía cuatro cierres en la misma hora antes de este día.</p>}
    <footer>Mínimo 4 cierres por motor y hora. Se evalúa el motor elegido al inicio del día. Las clasificaciones reconstruidas usan el historial disponible hasta la medianoche de Chicago.</footer>
  </>
}
function dateLabelISO(t:number){
  const parts=new Intl.DateTimeFormat('en-CA',{timeZone:zone,year:'numeric',month:'2-digit',day:'2-digit'}).formatToParts(t*1000)
  return ['year','month','day'].map(k=>parts.find(p=>p.type===k)?.value).join('-')
}
function Recent({slots,now,delay,research}:{research?:string;delay:number;slots:Slot[];now:number}){
  const [selector,setSelector]=useState('weighted')
  const [motor,setMotor]=useState(research&&research!=='next'?'v9':'')
  const key=motor||selector
  const tally=(rows:Slot[])=>{
    const closed=rows.map(r=>r.signals[key]).filter(s=>s?.actual!=null)
    const n=closed.length,hits=closed.filter(s=>s.signal===s.actual).length
    return <div className="hp-tally"><strong>{pct(hits,n)}</strong><Results hits={hits} n={n}/><span>{n} {n===1?'cierre':'cierres'}</span></div>
  }
  return <section className="pro-card hp hp-recent">
    <header><div><h2>Cierres de 15 minutos</h2><small>{dateLabel.format(now*1000)} · BTC/USD Coinbase · Chicago</small></div>
      <select aria-label="Ver un motor individual" value={motor} onChange={e=>setMotor(e.target.value)}><option value="">Motor del selector</option>
        {Object.entries(delay&&research?labels:motorNames).filter(([k])=>k!=='v8'||research==='next').map(([id,label])=><option key={id} value={id}>{label}</option>)}</select></header>
    <div className="hp-options">{Object.entries(selectors).map(([id,label])=><button key={id} aria-pressed={!motor&&selector===id} onClick={()=>{setMotor('');setSelector(id)}}>{label}</button>)}</div>
    <div className="hp-boxes">{[0,4].map(i=><div key={i}><small>{i?'HORA ACTUAL':'HORA ANTERIOR'} · {time(slots[i].t)} – {time(slots[i].t+3600)}</small>{tally(slots.slice(i,i+4))}</div>)}</div>
    <div className="hp-scroll"><table><thead><tr><th>Intervalo</th><th>Motor</th><th>Predicción</th><th>Cierre real</th><th>Resultado</th></tr></thead>
    <tbody>{slots.map(({t,signals})=>{
      const s=signals[key],active=t<=now&&now<t+900
      return <tr key={t} className={active?'hp-active':''}><th>{time(t)} – {time(t+900)}{dateLabel.format(t*1000)!==dateLabel.format(now*1000)&&<small>{dateLabel.format(t*1000)}</small>}</th>
        <td>{s?name(s.model):'—'}</td><td>{direction(s?.signal)}</td><td>{direction(s?.actual)}</td>
        <td>{t>now?'Próxima':!s?now<t+(delay?delay*60+(research==='next'?3:45):60)?'Esperando':'Sin señal':active?'En curso':s.actual==null?'Sin cierre':s.actual===s.signal?<b className="pro-up">✓ Acierto</b>:<b className="pro-down">× Error</b>}</td></tr>
    })}</tbody></table></div>
    <footer><b>Total de las dos horas · {motor?name(motor):selectors[selector as keyof typeof selectors]}</b>{tally(slots)}</footer>
  </section>
}
export default function HistoryPanel({delay=0,research}:{research?:string;delay?:number}){
  const [day,setDay]=useState('')
  const [compare,setCompare]=useState('')
  const [top,setTop]=useState(true)
  const [previous,setPrevious]=useState<Report|undefined>(undefined)
  const q=useQuery({queryKey:['history-panel',research,delay,day,compare],queryFn:async():Promise<Report>=>{
    const params=new URLSearchParams()
    if(day)params.set('day',day)
    if(compare)params.set('compare',compare)
    const r=await fetch((research?'/api/lab/pro-view/'+research:delay?'/api/v5/delay/'+delay:'/api/v5')+'/history-panel?'+params,{cache:'no-store',signal:AbortSignal.timeout(10000)})
    if(!r.ok)throw Error('Archivo no disponible')
    return r.json()
  },refetchInterval:10000,retry:1})
  const data=q.data,selected=data?.selected,other=data?.comparison
  useEffect(()=>{if(data?.slots?.length===8)setPrevious(data)},[data])
  const recent=data?.slots?.length===8?data:previous
  const choose=(s:string)=>{setDay(s);setCompare('')}
  const index=data&&selected?data.days.indexOf(selected.day):0
  return <>
    <section className="pro-card hp hp-daily">
      <header><div><h2>Historial de mejores horarios</h2><small>Inicio del día · Chicago {selected?.reconstructed?'· Clasificación reconstruida':''}</small></div>
      {data&&selected&&<div className="hp-options">
        <button aria-label="Día anterior" disabled={index>=data.days.length-1} onClick={()=>choose(data.days[index+1])}>‹</button>
        <select aria-label="Fecha del historial" value={day} onChange={e=>choose(e.target.value)}><option value="">Hoy · {dateText(data.days[0])}</option>
          {data.days.slice(1).map(x=><option key={x} value={x}>{dateText(x)}</option>)}</select>
        <button aria-label="Día siguiente" disabled={!index} onClick={()=>choose(index===1?'':data.days[index-1])}>›</button>
      </div>}</header>
      {q.isError&&<p>Archivo sin actualizar. Reintentando…</p>}
      {data&&selected?<><div className="hp-options"><button aria-pressed={top} onClick={()=>setTop(true)}>Top 5</button><button aria-label="Ver las 24 horas del archivo" aria-pressed={!top} onClick={()=>setTop(false)}>24 horas</button>
        <label>Comparar con <select value={other?.day??''} disabled={!other} onChange={e=>setCompare(e.target.value)}>
          {!other&&<option value="">Sin día anterior</option>}
          {data.days.filter(x=>x<selected.day).map(x=><option key={x} value={x}>{dateText(x)}</option>)}</select>{other?.reconstructed&&<small>Reconstruida</small>}</label></div>
        <Daily day={selected} other={other} top={top} now={data.now}/></>:!q.isError&&<p>Preparando historial…</p>}
    </section>
    {recent&&<Recent research={research} delay={delay} slots={recent.slots} now={recent.now}/>}
  </>
}
