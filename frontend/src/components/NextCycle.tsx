import ProView from './ProView'
import {useState} from 'react'
import {useQuery} from '@tanstack/react-query'
import {motorNames,hourLabel,hourKey,hourlyRanking,type HourlyIndividual} from './hourlyPerformance'
import './lab.css'

type Row={t:number;ref:number;price:number;close:number|null;actual:number|null;signals:Record<string,number>;picks:Record<string,string>;made:number;observed:number}
type Report={t:number;server:number;updated:number;ref:number|null;history:Row[];stats:HourlyIndividual['models']}
const names:Record<string,string>={...motorNames,original:'Horario original',weighted:'70/20/10',historical:'Histórico 100 %',v7:'V7',v7_test:'V7 prueba',v8:'V8 · Microestructura',v9:'V9 · 2:49'}
const clock=new Intl.DateTimeFormat('es-US',{timeZone:'America/Chicago',hour:'2-digit',minute:'2-digit',second:'2-digit',hourCycle:'h23'})
const at=(t:number)=>clock.format(t*1000)
const date=(t:number)=>new Date(t*1000).toLocaleDateString('es-US',{day:'numeric',month:'short',timeZone:'America/Chicago'})
const price=(p:number|null)=>p==null?'Por confirmar':p.toLocaleString('en-US',{style:'currency',currency:'USD'})
const pct=(hits:number,n:number)=>n?(100*hits/n).toFixed(1)+' %':'—'
const name=(k:string)=>names[k]??k
const signal=(n?:number)=><b className={n===1?'rise':n===0?'fall':''}>{n===1?'↑ SUBE':n===0?'↓ BAJA':'—'}</b>
const load=async():Promise<Report>=>{
 const r=await fetch('/api/lab/next-cycle/status',{cache:'no-store',signal:AbortSignal.timeout(9000)})
 if(!r.ok)throw Error()
 return r.json()
}
export default function NextCycle(){
 return <ProView research="next"><details id="research-more" style={{minWidth:0,overflowX:"auto"}} className="pro-card" open><summary>Detalle de ciclos · Pro 2:49</summary><CycleExtras/></details></ProView>
}
function CycleExtras(){
 const [hour,pick]=useState('')
 const [selected,select]=useState(0)
 const [filter,change]=useState(-1)
 const q=useQuery({queryKey:['next-cycle'],queryFn:load,refetchInterval:query=>{
  const s=(query.state.data as Report|undefined)?.server??0
  return Math.abs(s%900-169)<8||s%900>894?750:3000
 }})
 const d=q.data
 if(!d)return <div style={{padding:24}}>{q.isError?'No se pudo consultar el panel. Reintentando…':'Consultando Coinbase…'}</div>
 const live=d.history.find(r=>r.t===d.t)
 const row=selected?d.history.find(r=>r.t===selected):live
 const votes=row?.signals??{}
 const keys=[...new Set([...Object.keys(names),...Object.keys(d.stats),...Object.keys(votes)])]
 const stats=(k:string)=>hour?d.stats[k]?.hours[hour]:d.stats[k]
 const hours=Array.from({length:24},(_,i)=>String(i).padStart(2,'0'))
 const ranks=hours.map(h=>({h,list:hourlyRanking({timezone:'America/Chicago',models:d.stats},h)}))
 const leaders=ranks.map(({h,list})=>({h,m:list.find(m=>m.n>=4)})).filter(x=>x.m).sort((a,b)=>b.m!.order-a.m!.order).slice(0,5)
 const left=Math.max(0,Math.ceil(d.t+(d.server<d.t+169?169:900)-d.server))
 const stale=q.isError||d.server-d.updated>65
 const label=d.server<d.t+169?'para la señal':'para el cierre'
 const current=hourKey(d.t)
 return <div className="lab9"><div className="labBody">
 <small>BTC / USD · COINBASE · HORA DE CHICAGO</small>
 <h1>Panel Pro · 2:49</h1>
 {stale&&<p role="alert">Actualización atrasada. Última lectura a las {at(d.updated)}.</p>}
 <div className="labGrid">
 <article><small>ANÁLISIS · 17 MIN 49 S</small><strong>{at(d.t-900)} – {at(d.t+169)}</strong>Referencia {at(d.t)} · {price(d.ref)}</article>
 <article><small>SEÑAL FIJA · {at(d.t+169)}</small>
 <strong>{live?'PUBLICADA':d.server<d.t+169?'ANALIZANDO':d.server<d.t+173?'CALCULANDO':'SIN LECTURA VÁLIDA'}</strong>
 {live?'Cotización '+price(live.price)+' · '+at(live.observed):'Se omiten los ciclos sin datos a tiempo.'}</article>
 <article><small>CIERRE · {at(d.t+900)}</small><strong>{Math.floor(left/60)}:{String(left%60).padStart(2,'0')} {label}</strong>Próxima señal {at(d.t+1069)}</article>
 </div>
 <section><h2>Mejores horarios · todos los días</h2>
 <p>Hora de apertura del intervalo evaluado. Mínimo 4 cierres por motor y hora. Orden por límite inferior de Wilson al 95 %.</p>
 {leaders.length?leaders.map(({h,m})=><button key={h} onClick={()=>pick(h)} aria-pressed={hour===h}>{hourLabel(h)} {h===current?'· AHORA':''}<br/>{name(m!.id)} · {pct(m!.hits,m!.n)} · {m!.hits}/{m!.n}</button>):'Acumulando cierres propios.'}
 </section>
 <section><h2>Motores y selectores · {row?at(row.t)+' – '+at(row.t+900):'Ahora'}</h2>
 <p>Señales de apertura ajustadas al minuto 2:49. Toca un grupo para ver sus motores.</p>
 <select style={{background:'#192d43',maxWidth:'100%',padding:9}} aria-label="Intervalo" value={selected} onChange={e=>{select(+e.target.value);change(-1)}}>
 <option value={0}>Ahora · {at(d.t)} – {at(d.t+900)}</option>
 {d.history.filter(r=>r.t<d.t).map(r=><option key={r.t} value={r.t}>{date(r.t)} · {at(r.t)} – {at(r.t+900)}</option>)}</select>
 <select style={{background:'#192d43',padding:9}} aria-label="Hora de estadísticas" value={hour} onChange={e=>pick(e.target.value)}><option value="">Todas las horas</option>{hours.map(h=><option key={h} value={h}>{hourLabel(h)}</option>)}</select>
 {row&&<p>{price(row.ref)} → {price(row.close)} · {row.actual===null?'Pendiente de cierre':signal(row.actual)} · Señal {at(row.made)}</p>}
 <div>{[1,0,2].map(v=><button key={v} onClick={()=>change(filter===v?-1:v)} aria-pressed={filter===v}>{v===1?'↑ SUBEN':v===0?'↓ BAJAN':'SIN SEÑAL'} · {keys.filter(k=>(votes[k]??2)===v).length}</button>)}</div>
 <div className="labScroll"><table><thead><tr><th>Motor</th><th>Señal</th><th>Resultado</th><th>Aciertos</th><th>Errores</th><th>Precisión</th></tr></thead>
 <tbody>{keys.filter(k=>filter===-1||(votes[k]??2)===filter).sort((a,b)=>(votes[b]!=null?1:0)-(votes[a]!=null?1:0)||(stats(b)?.n??0)-(stats(a)?.n??0)).map(k=>{
 const s=stats(k),id=row?.picks[k]
 return <tr key={k}><td>{name(k)}{id&&id!==k&&<small> · {name(id)}</small>}</td><td>{signal(votes[k])}</td><td>{row?.actual==null||votes[k]==null?'—':votes[k]===row.actual?'Acierto':'Error'}</td><td className="rise">{s?.hits??0}</td><td className="fall">{s?s.n-s.hits:0}</td><td>{s?pct(s.hits,s.n):'—'}</td></tr>
 })}</tbody></table></div>
 <p>Historial de los últimos 192 intervalos guardados. El conteo acumula todos los días desde la activación. SUBE si el cierre supera la referencia, BAJA si es inferior o igual.</p></section>
 <section><h2>Rendimiento por hora · Chicago</h2><p>Selecciona una hora para comparar todos los motores en la tabla superior. Clasificación por muestra ajustada.</p>
 <div className="labScroll"><table><thead><tr><th>Hora</th><th>Mejor motor</th><th>Aciertos</th><th>Errores</th><th>Precisión</th></tr></thead><tbody>
 {ranks.map(({h,list})=>{const m=list[0];return <tr key={h}><td><button aria-pressed={hour===h} onClick={()=>{pick(hour===h?'':h);change(-1)}}>{hourLabel(h)} {h===current?'· AHORA':''}</button></td><td>{m?name(m.id):'—'}</td><td>{m?.hits??0}</td><td>{m?m.n-m.hits:0}</td><td>{m?pct(m.hits,m.n):'—'}</td></tr>})}
 </tbody></table></div>
 <details><summary>Cómo se calcula</summary><p>Se ajusta cada puntuación de apertura de BTC según el cambio desde la referencia, la volatilidad de la ventana de análisis y el tiempo restante. Se usa la última operación de Coinbase recibida antes del corte, con antigüedad máxima de 5 segundos. Los selectores usan solo cierres propios. V9 exige movimiento y consenso. Las fuentes externas y el oro quedan separados.</p></details>
 </section></div></div>
}
