import GoldReports from './GoldReports'
import {useState,useMemo,useEffect,useRef} from 'react'
import {useQuery} from '@tanstack/react-query'
import {Activity,Trophy,Clock3} from 'lucide-react'
import {sampleConfidence,hourKey,hourLabel,hourlyRanking,type HourlyIndividual} from './hourlyPerformance'
import {goldNames as selectorNames} from './goldNames'
import GoldDay from './GoldDay'
import './pro.css'
import './gold-panel.css'
type Side='SUBE'|'BAJA'
type Row={id:string;side?:Side}
const pct=(n:number)=>(100*n).toFixed(1)+' %'
function BestHours({now,data,fresh,onOpen,rows,start,end}:{rows:Row[];start:number;end:number;now:number;data?:HourlyIndividual;fresh:boolean;onOpen:()=>void}){
  const current=hourKey(now)
  const [rawHours,setRawHours]=useState(false)
  const top=useMemo(()=>Array.from({length:24},(_,i)=>{
    const hour=String(i).padStart(2,'0')
    const best=hourlyRanking(data,hour,rawHours).find(r=>r.n>=4)
    return best?{...best,hour}:null
  }).filter((r):r is NonNullable<typeof r>=>!!r)
    .sort((a,b)=>b.order-a.order||b.n-a.n||Number(a.hour)-Number(b.hour)).slice(0,5),[data,rawHours])
  const dialog=useRef<HTMLDialogElement>(null)
  const [chosen,choose]=useState<string|null>(null)
  const card=top.find(r=>r.hour===chosen)
  const signal=fresh&&card?rows.find(row=>row.id===card.id)?.side:undefined
  const clock=(n:number)=>new Date(n*1000).toLocaleTimeString('en-US',{timeZone:'America/Chicago',hour:'2-digit',minute:'2-digit',hourCycle:'h23'})
  useEffect(()=>{
    if(card) dialog.current?.showModal()
    else dialog.current?.close()
  },[card?.hour])
  const distance=(h:string)=>(Number(h)-Number(current)+24)%24||24
  const next=top.filter(r=>r.hour!==current).sort((a,b)=>distance(a.hour)-distance(b.hour))[0]
  return <section className="pro-card best-hours" aria-label="Mejores horarios del día">
    <header><div><h2><Trophy size={23} color="#ffc54b"/>Mejores horarios del día</h2>
      <small>Historial completo · Todos los días · Chicago</small></div>
      <span>{fresh?'Actualización cada 15 min':'Actualización pendiente'}</span></header>
    <div className="hp-options"><button type="button" aria-pressed={!rawHours} onClick={()=>setRawHours(false)}>Ajustado por muestra</button><button type="button" aria-pressed={rawHours} onClick={()=>setRawHours(true)}>Histórico sin ajuste</button></div>
    <div className="best-grid">{top.map(r=><article key={r.hour} className={r.hour===current?'is-current':''}>
      <div>{r.hour===current?<b>AHORA</b>:next===r?<b>PRÓXIMO</b>:null}</div>
      <strong><button className="hour-tap" type="button" aria-haspopup="dialog"
        aria-label={hourLabel(r.hour)+' · Ver señal de '+(selectorNames[r.id]??r.id)}
        onClick={()=>choose(r.hour)}>{hourLabel(r.hour)}</button></strong><span>{selectorNames[r.id]??r.id}</span>
      <em style={{color:r.precision>=.75?'#53ef9a':r.precision>=.55?'#ffd16e':'#ff788b'}}>{pct(r.precision)}</em>
      <small>{r.hits} {r.hits===1?'acierto':'aciertos'} · {r.n-r.hits} {r.n-r.hits===1?'error':'errores'}</small>
    {!rawHours&&<small>Índice de orden · {pct(r.order)}</small>}
    <small>Confianza por muestra · {sampleConfidence(r.n)}</small>
    </article>)}</div>
    <dialog className="hour-signal" ref={dialog} aria-label="Señal actual del motor" onClose={()=>choose(null)}
      onClick={e=>{if(e.target===e.currentTarget) dialog.current?.close()}}>
      <div aria-live="polite">
        {card&&<>
          <small>Horario elegido · {hourLabel(card.hour)}</small>
          <h3>{selectorNames[card.id]??card.id}</h3>
          <strong style={{color:signal==='SUBE'?'#53ef9a':signal==='BAJA'?'#ff788b':'#c7d4e4'}}>
            {signal==='SUBE'?'↑ SUBE':signal==='BAJA'?'↓ BAJA':'Sin señal vigente'}
          </strong>
          <p>Intervalo actual · {clock(start)} – {clock(end)} · Chicago</p>
        </>}
        <button type="button" onClick={()=>dialog.current?.close()}>Cerrar</button>
      </div>
    </dialog>
    {!top.length&&<p>Esperando horarios con cuatro cierres por motor.</p>}
    <footer><small>Ahora {hourLabel(current)} · Mínimo 4 cierres · {rawHours?"Precisión observada":"Orden por límite inferior de Wilson al 95 %. El porcentaje principal muestra aciertos reales."}</small>
      <button type="button" onClick={onOpen}>Ver 24 horas</button></footer>
  </section>
}

import type {Data} from './GoldView'
type Entry={t:number;ref:number;final:number|null;made:number;scores:Record<string,number>;choices:Record<string,string>}
type Report=HourlyIndividual & {rows:Entry[]}
const cash=(x?:number|null)=>x==null?'—':'$'+x.toLocaleString('en-US',{minimumFractionDigits:2,maximumFractionDigits:3})
const time=(t:number)=>new Date(t*1000).toLocaleTimeString('es-US',{hour:'2-digit',minute:'2-digit',timeZone:'America/Chicago'})
const unavailable:Record<string,string>={v8:'Requiere 240 muestras con diferencial y 16 minutos consecutivos',depth:'Requiere libro de órdenes',flow:'Requiere operaciones ejecutadas',pressure:'Requiere volumen negociado',five:'Requiere DeepLOB',mix:'Requiere 365 días de oro'}
const voters=['v6','v5','transformer','hybrid','adaptive','hybrid_adaptive','blend','tcn','lstm','xgb','pressure','depth']
const selectors=['weighted_hour','hour_selector','historical_hour','v7']
const direction=(x?:number):Side|undefined=>x==null?undefined:x>=.5?'SUBE':'BAJA'
const color=(x?:number)=>x==null?'pro-neutral':x>=.5?'pro-up':'pro-down'
function Chart({bars,refPrice}:{bars:number[][];refPrice?:number}){
 const [step,set]=useState(5)
 const groups=new Map<number,number[]>()
 for(const [t,o,h,l,c] of bars){
   const bucket=Math.floor(t/(60*step))*60*step
   const prior=groups.get(bucket)
   groups.set(bucket,prior?[bucket,prior[1],Math.max(h,prior[2]),Math.min(l,prior[3]),c]:[bucket,o,h,l,c])
 }
 const points=[...groups.values()].slice(-72)
 const lo=Math.min(...points.map(b=>b[3]),refPrice??Infinity),hi=Math.max(...points.map(b=>b[2]),refPrice??-Infinity)
 const y=(v:number)=>22+242*(hi-v)/(hi-lo||1)
 const gap=640/Math.max(12,points.length)
 return <section className="pro-card pro-chart"><div className="pro-card-head"><h2>Oro / USD</h2><div className="pro-day-tabs">{[1,5,15].map(i=><button key={i} aria-pressed={step===i} onClick={()=>set(i)}>{i}m</button>)}</div></div>
 {points.length?<><svg viewBox="0 0 750 302" width="100%" role="img" aria-label="Velas del precio medio de oro">
 {[0,.25,.5,.75,1].map(i=>{const v=lo+i*(hi-lo);return <g key={i}><path d={'M0 '+y(v)+'h650'} stroke="#294058"/><text x={655} y={y(v)+4} fill="#aec0d2" fontSize="13">{cash(v)}</text></g>})}
 {points.map(([t,o,h,l,c],i)=>{const x=(i+.5)*gap,col=c>=o?'#53ef9a':'#ff788b';return <g key={t}><title>{time(t)+' · '+[o,h,l,c].map(x=>cash(x)).join(' / ')}</title><path d={'M'+x+' '+y(h)+'V'+y(l)} stroke={col}/><rect x={x-gap*.32} width={gap*.64} y={Math.min(y(o),y(c))} height={Math.max(1,Math.abs(y(o)-y(c)))} fill={col}/></g>})}
 {refPrice!=null&&<path d={'M0 '+y(refPrice)+'h650'} stroke="#ffd16e" strokeDasharray="6 4"/>}
 <text x="0" y="292" fill="#aec0d2">{time(points[0][0])}</text><text x="564" y="292" fill="#aec0d2">{time(points[points.length-1][0])}</text></svg>
 <small>Swissquote · Velas de muestras del precio medio · Se omiten huecos · Referencia en amarillo</small></>:<p>Esperando la primera vela de oro…</p>}</section>
}
export default function GoldPanel({d,now,status,fresh,remaining}:{d:Data;now:number;status:string;fresh:boolean;remaining:string}){
 const {data,isError}=useQuery<Report>({queryKey:['xau-pro'],queryFn:async()=>{
   const r=await fetch('/api/gold/pro',{cache:'no-store',signal:AbortSignal.timeout(10000)})
   if(!r.ok)throw Error()
   return r.json()
 },refetchInterval:now%900<70?5000:30000})
 const [focus,pick]=useState('weighted_hour'),[hours,toggle]=useState(true),[group,open]=useState('')
 const start=Math.floor(now/900)*900,end=start+900
 const live=fresh&&d.live?.t===start?d.live:null
 const current=live&&!isError&&data?.rows?.[0]?.t===start?data.rows[0]:null
 const scores:Record<string,number>=live?{...current?.scores,hybrid:live.hybrid,empirical:live.empirical}:{}
 const models=data?.models??{}
 const engineData=useMemo(()=>data?{timezone:data.timezone,models:Object.fromEntries(Object.entries(data.models??{}).filter(([id])=>!selectors.includes(id)))}:undefined,[data])
 const rows=Object.keys(selectorNames).map(id=>({id,side:direction(scores[id])}))
 const active=rows.filter(r=>voters.includes(r.id))
 const selected=scores[focus]
 const history=(data?.rows??[]).filter(r=>r.t<start&&r.scores[focus]!=null)
 const tabs=useRef<HTMLElement>(null)
 const signal=(id:string)=><b className={color(scores[id])}>{direction(scores[id])??'—'}</b>
 const note=(id:string)=>current?.choices[id]?selectorNames[current.choices[id]]:scores[id]!=null?'':unavailable[id]??(selectors.includes(id)?'Mínimo 4 cierres en esta hora':!live?'Esperando apertura válida':'Sin señal · requiere serie continua y entrenamiento')
 return <div className="pro-wrap au-pro">
 <div className="pro-heading"><div><span className="pro-eyebrow"><Activity size={14}/> SWISSQUOTE · XAU/USD</span><h1>Panel Pro · Oro</h1></div><span>{status} · {cash(d.quote?.price)}</span></div>
 {(!data?.models||isError)&&<p role="status">{isError?'Reconectando con el historial de oro…':'Cargando motores de oro…'}</p>}
 <section className="pro-card pro-votes"><div className="pro-votes-title"><h2>Votos de los motores</h2><small>{time(start)} – {time(end)} · Chicago</small></div>
 <div className="pro-votes-counts">{['up','down','wait'].map((k,i)=>{
 const list=active.filter(r=>r.side===['SUBE','BAJA',undefined][i])
 return <button key={k} className={'pro-vote pro-vote-'+k} aria-expanded={group===k} onClick={()=>open(group===k?'':k)}><span>{['SUBEN','BAJAN','SIN SEÑAL'][i]}</span><strong>{list.length}</strong></button>})}</div>
 {group&&<ul className="pro-vote-list">{active.filter(r=>r.side===(group==='up'?'SUBE':group==='down'?'BAJA':undefined)).map(r=><li key={r.id}>{selectorNames[r.id]} {signal(r.id)}</li>)}</ul>}
 <div className="pro-votes-foot"><small>{active.filter(r=>r.side).length} de {active.length} con señal vigente</small><small>Conteo de señales, no probabilidad</small></div></section>
 <section className="pro-hero pro-card"><div className="pro-period"><small>INTERVALO DE 15 MIN</small><b>{time(start)} – {time(end)}</b><span>{selectorNames[focus]}</span></div>
 <div className="pro-main-signal"><span className={color(selected)}>{direction(selected)??'EN ESPERA'}</span><small>Referencia {cash(live?.ref)} · {note(focus)}</small></div>
 <div className="pro-estimates"><div><small>SUBE</small><strong className="pro-up">{selected==null?'—':pct(selected)}</strong></div><div><small>BAJA O IGUAL</small><strong className="pro-down">{selected==null?'—':pct(1-selected)}</strong></div></div>
 <div className="pro-clock"><small><Clock3 size={14}/> CIERRE DEL INTERVALO</small><strong>{remaining}</strong></div></section>
 <BestHours now={now} rows={rows} data={engineData} fresh={fresh&&!isError} start={start} end={end} onOpen={()=>{toggle(true);tabs.current?.scrollIntoView()}}/>
 <div className="au-columns"><div className="au-stack"><Chart bars={d.bars??[]} refPrice={live?.ref}/>
 <section ref={tabs} className="pro-card pro-engines" style={{maxHeight:820,overflowY:'auto'}}><div className="pro-card-head"><h2>{hours?'Rendimiento por horario':'Motores de predicción'}</h2></div>
 <div className="pro-day-tabs"><button aria-pressed={hours} onClick={()=>toggle(true)}>24 horas</button><button aria-pressed={!hours} onClick={()=>toggle(false)}>Motores en vivo</button></div>
 {hours?<GoldDay data={engineData} now={now} fresh={fresh&&!isError}/>:<><div className="pro-engine-labels"><span>Motor</span><span>Dirección</span><span>Acierto registrado</span></div>
 {rows.map(({id})=>{const m=models[id];return <button className="pro-engine" key={id} aria-pressed={id===focus} onClick={()=>{pick(id);tabs.current?.closest('.pro-shell')?.scrollTo({top:0})}}><span><b>{selectorNames[id]}</b><small>{note(id)}</small></span>{signal(id)}<span className="pro-result">{m?.n?pct(m.hits/m.n):'—'}<small>{m?.n?m.hits+'/'+m.n+' · '+(m.n-m.hits)+' errores':'Sin cierres'}</small></span></button>})}</>}</section></div>
 <section className="pro-card pro-market"><div className="pro-target-section"><h2>PRECIO MEDIO · XAU/USD</h2><strong className="pro-strike">{cash(d.quote?.price)}</strong><small>Bid {cash(d.quote?.bid)} · Ask {cash(d.quote?.ask)}</small><small>Referencia fija · {cash(live?.ref)}</small></div>
 {selectors.map(id=><div key={id} className="pro-fixed-section"><h2>{selectorNames[id]}</h2><span>{note(id)}</span><strong>{signal(id)}</strong><small>{id==='weighted_hour'?'70 % hora · 20 % últimos 20 · 10 % últimos 4':''}</small><small>Aciertos propios · {models[id]?.n?models[id].hits+'/'+models[id].n:'Sin cierres'}</small></div>)}
 <p>Solo oro · Modelos experimentales adaptados a precios XAU/USD. Puntajes sin calibrar. Swissquote no aporta volumen negociado, operaciones ni libro de órdenes.</p></section></div>
 <GoldReports bars={d.bars} report={data} start={start} now={now}/>
 <section className="pro-card"><h2>Historial · {selectorNames[focus]}</h2><div className="pro-history">{history.filter(r=>r.final!=null).slice(0,24).map(r=><span key={r.t} title={time(r.t)} className={(r.scores[focus]>=.5)===(r.final!>r.ref)?'hit':'miss'}/>)}</div>
 {history.length===0&&<p>Sin intervalos anteriores para este motor en las últimas 192 señales de oro.</p>}
 <details><summary>Ver intervalos · Chicago</summary>{history.map(r=><div className="au-line" key={r.t}><span>{new Date(r.t*1000).toLocaleDateString('es-US',{timeZone:'America/Chicago'})} · {time(r.t)}</span><span>{direction(r.scores[focus])}</span><span>{cash(r.ref)} → {cash(r.final)}</span><b>{r.final==null?now<r.t+960?'Pendiente':'Sin cierre':(r.scores[focus]>=.5)===(r.final>r.ref)?'Acierto':'Fallo'}</b></div>)}</details></section>
 <section className="pro-card"><h2>Comparación de motores · Últimas 24 horas</h2>
 <div className="au-table"><table><thead><tr>{['Motor','Cierres','Aciertos','Errores','Precisión','Sin señal','Sin cierre'].map(h=><th key={h}>{h}</th>)}</tr></thead><tbody>
 {rows.map(({id})=>{const slots=(data?.rows??[]).filter(r=>r.t>=start-86400&&r.t<start),calls=slots.filter(r=>r.scores[id]!=null),closed=calls.filter(r=>r.final!=null),hits=closed.filter(r=>(r.scores[id]>=.5)===(r.final!>r.ref)).length
 return <tr key={id}><td>{selectorNames[id]}</td><td>{closed.length}</td><td>{hits}</td><td>{closed.length-hits}</td><td>{closed.length?pct(hits/closed.length):'—'}</td><td>{slots.length-calls.length}</td><td>{calls.filter(r=>r.final==null&&now>=r.t+960).length}</td></tr>})}</tbody></table></div><p>Solo intervalos registrados de oro. Sin señal incluye los intervalos anteriores a la activación de cada motor. Los cierres ausentes no cuentan como errores.</p></section>
 </div>
}
