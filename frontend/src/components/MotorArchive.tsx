import {useState} from 'react'
import {useQuery} from '@tanstack/react-query'
import {motorNames} from './hourlyPerformance'

type Signal={model:string;signal:number;actual:number|null}
type Slot={t:number;signals:Record<string,Signal>;review?:{original:number|null;alternate:number|null;sources:string;verified:number}}
type Report={mode?:string;delay?:number;start:number;end:number;now:number;first:number;slots:Slot[]}
type Quality={primary_absent:number;backup:number;absent:number;verified:number;pending:number;recovered:number}
export type AuditStatus={quality?:Quality;balanced_fit?:{n:number};balanced_error?:string}
const names:Record<string,string>={...motorNames,original:'Selector original',weighted:'Selector 70/20/10',historical:'Histórico 100 %',v7:'V7 adaptativo',v7_test:'V7 · Pesos en prueba'}
const archiveNames=(mode?:string):Record<string,string>=>mode?{...names,v9:'V9',...(mode==='next'?{v8:'V8 · Microestructura'}:{})}:names
const fmt=new Intl.DateTimeFormat('sv-SE',{timeZone:'America/Chicago',year:'numeric',month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit',hourCycle:'h23'})
const local=(t:number)=>fmt.format(new Date(t*1000)).replace(' ','T')
function epoch(s:string,last=false){
  const stamp=Date.parse(s+'Z')/1000
  if(!Number.isFinite(stamp))return NaN
  // Repeated fall-back hour includes both occurrences. Reject spring-forward holes.
  const matches=[5,6].map(h=>stamp+h*3600).filter(t=>local(t)===s)
  return matches.length?matches[last?matches.length-1:0]:NaN
}
const label=(t:number)=>local(t).slice(5).replace('T',' ')
const side=(v?:number|null)=>v==null?'—':v?'SUBE':'BAJA'
const rate=(a:number,n:number)=>n?(100*a/n).toLocaleString('es-ES',{maximumFractionDigits:2})+' %':'—'
function stats(slots:Slot[],k:string){
  const signals=slots.map(s=>s.signals[k]).filter(Boolean)
  const closed=signals.filter(s=>s.actual!=null)
  const hits=closed.filter(s=>s.actual===s.signal).length
  return {k,n:closed.length,hits,errors:closed.length-hits,waiting:signals.length-closed.length,missing:slots.length-signals.length}
}
function download(data:Report){
  const names=archiveNames(data.mode),keys=Object.keys(names)
  const csv=['Inicio Chicago,Inicio UTC,Motor o selector,Motor elegido,Señal,Cierre,Resultado,Cierre verificado USD']
  for(const row of data.slots.filter(s=>!data.delay||(s.t>=data.first&&s.t<=data.now)))for(const k of keys){
    const s=row.signals[k]
    const result=!s?(row.t>data.now?'Próxima':'Sin señal'):s.actual==null?'Sin cierre':s.signal===s.actual?'Acierto':'Error'
    csv.push([local(row.t),new Date(row.t*1000).toISOString(),names[k],s?names[s.model]??s.model:'',side(s?.signal),side(s?.actual),result,row.review?.verified??''].join(','))
  }
  const a=document.createElement('a')
  a.href=URL.createObjectURL(new Blob(['\ufeff'+csv.join('\r\n')],{type:'text/csv;charset=utf-8'}))
  a.download='BTC-motores-'+(data.mode?data.mode+'-':data.delay?data.delay+'min-':'')+local(data.start).slice(0,10)+'-'+local(data.end).slice(0,10)+'.csv'
  a.click()
  setTimeout(()=>URL.revokeObjectURL(a.href),2000)
}
function Breakdown({data}:{data:Report}){
  const names=archiveNames(data.mode),keys=Object.keys(names)
  const [chosen,setChosen]=useState('weighted')
  const [mode,setMode]=useState('total')
  const [page,setPage]=useState(0)
  const rows=data.slots.filter(s=>s.t>=data.first&&s.t<=data.now)
  const total=stats(rows,chosen)
  const paired=rows.filter(r=>r.signals.v7?.actual!=null&&r.signals.v7_test?.actual!=null)
  const original=stats(paired,'v7'),test=stats(paired,'v7_test')
  const corrections=rows.filter(r=>r.review)
  const hours=new Map<number,Slot[]>()
  for(const row of rows){
    const h=Math.floor(row.t/3600)*3600
    if(!hours.has(h))hours.set(h,[])
    hours.get(h)!.push(row)
  }
  const view=mode==='hour'?[...hours].map(([h,s])=>({...stats(s,chosen),k:label(h)})):keys.map(k=>stats(rows,k)).sort((a,b)=>Number(b.n>0)-Number(a.n>0))
  const change=(v:string)=>{setMode(v);setPage(0)}
  const count=mode==='detail'?rows.length:view.length
  const start=mode==="total"?0:page*24
  return <>
    <div className="hp-options">{['total','hour','detail'].map((v,i)=><button key={v} aria-pressed={mode===v} onClick={()=>change(v)}>{['Todos los motores','Por hora','Cada 15 min'][i]}</button>)}
      <select aria-label="Motor o selector del archivo" value={chosen} onChange={e=>{setChosen(e.target.value);change('hour')}}>{keys.map(k=><option key={k} value={k}>{names[k]}</option>)}</select>
      <button onClick={()=>download(data)}>Exportar CSV</button>
    </div>
    <div className="hp-tally"><b>{names[chosen]}</b><span className="pro-up">{total.hits} aciertos</span><span className="pro-down">{total.errors} errores</span><strong>{rate(total.hits,total.n)}</strong> · {total.n} cierres</div>
    <small>{rows.length} intervalos iniciados · Solo se cuentan señales cerradas. Fin excluido. Pulsa un motor para ver sus horas. Desliza para ver todas las columnas.</small>
    <p>V7 · {paired.length} cierres comunes · Original {original.hits} aciertos · Pesos en prueba {test.hits} aciertos</p>
    {corrections.length>0&&<details><summary>{corrections.length} cierres verificados en este rango</summary>{corrections.map(r=><p key={r.t}>{label(r.t)} · Original {r.review?.original??'—'} · V6 {r.review?.alternate??'—'} · Verificado {r.review?.verified} USD {r.review?.sources.includes("advanced_15m")?"· Vela Coinbase de 15 min confirmada":""}</p>)}</details>}
    <div className="hp-scroll"><table>
      {mode==='detail'?<><thead><tr><th>Inicio</th><th>Motor elegido</th><th>Señal</th><th>Cierre</th><th>Resultado</th></tr></thead>
      <tbody>{rows.slice(start,start+24).map(row=>{
        const s=row.signals[chosen]
        return <tr key={row.t}><th>{label(row.t)}</th><td>{s?names[s.model]??s.model:'—'}</td><td>{side(s?.signal)}</td><td>{side(s?.actual)}</td><td>{!s?'Sin señal':s.actual==null?'Sin cierre':s.actual===s.signal?<b className="pro-up">Acierto</b>:<b className="pro-down">Error</b>}</td></tr>
      })}</tbody></>:<><thead><tr><th>{mode==='hour'?'Hora de inicio':'Motor o selector'}</th><th>Cierres</th><th>Aciertos</th><th>Errores</th><th>Precisión</th><th>Sin señal</th><th>Sin cierre</th></tr></thead>
      <tbody>{view.slice(start,mode==="total"?count:start+24).map((r,i)=><tr key={i} className={r.k===chosen?'hp-active':''}><th>{mode==='hour'?r.k:<button onClick={()=>{setChosen(r.k);change('hour')}}>{names[r.k]}</button>}</th>
      <td>{r.n}</td><td className="pro-up">{r.hits}</td><td className="pro-down">{r.errors}</td><td>{rate(r.hits,r.n)}</td><td>{r.missing}</td><td>{r.waiting}</td></tr>)}</tbody></>}
    </table></div>
    {mode!=="total"&&count>24&&<footer><button disabled={!page} onClick={()=>setPage(page-1)}>Anterior</button>{page+1} / {Math.ceil(count/24)}<button disabled={start+24>=count} onClick={()=>setPage(page+1)}>Siguiente</button></footer>}
  </>
}
export default function MotorArchive({now,audit,delay=0,research}:{research?:string;delay?:number;now:number;audit?:AuditStatus}){
  const end=Math.floor(now/3600)*3600
  const [from,setFrom]=useState(()=>local(end-86400))
  const [until,setUntil]=useState(()=>local(end))
  const [range,setRange]=useState([end-86400,end])
  const [error,setError]=useState('')
  const q=useQuery({queryKey:['motor-archive',research,delay,...range.map(String)],queryFn:async():Promise<Report>=>{
    const r=await fetch((research?'/api/lab/pro-view/'+research:delay?'/api/v5/delay/'+delay:'/api/v5')+'/motors?start='+range[0]+'&end='+range[1],{cache:'no-store',signal:AbortSignal.timeout(15000)})
    if(!r.ok)throw Error('Archivo no disponible')
    return r.json()
  },refetchInterval:range[1]>=now-900?30000:false,retry:1})
  const health=audit?.quality
  return <section className="pro-card hp motor-file">
    <h2>Historial de todos los motores</h2><small>Chicago · Elige hasta 32 días por consulta · Intervalos de 15 minutos</small>
    <form className="hp-options" onSubmit={e=>{
      e.preventDefault()
      const a=epoch(from),b=epoch(until,true)
      if(!(b>a&&b-a<=32*86400&&a%900===0&&b%900===0)){setError('Revisa las fechas y usa minutos 00, 15, 30 o 45.');return}
      setError('');setRange([a,b])
    }}>
      <label>Desde<input type="datetime-local" step="900" required value={from} onChange={e=>setFrom(e.target.value)}/></label>
      <label>Hasta<input type="datetime-local" step="900" required value={until} onChange={e=>setUntil(e.target.value)}/></label>
      <button type="submit">Consultar</button>
      <button type="button" onClick={()=>{setFrom(local(end-86400));setUntil(local(end));setRange([end-86400,end]);setError('')}}>Últimas 24 h completas</button>
    </form>
    {error&&<p role="alert">{error}</p>}
    {q.data?<><p>Consulta · {local(range[0]).replace('T',' ')} — {local(range[1]).replace('T',' ')} · Registros desde {local(q.data.first).replace('T',' ')}</p><Breakdown key={range.join('-')} data={q.data}/></>:<p>{q.isError?'No se pudo consultar el registro.':'Consultando…'}</p>}
    <details><summary>Control del historial y pruebas de motores</summary>
      {health&&<p>Historial completo · {health.primary_absent} sin V5 principal · {health.backup} con respaldo · {health.absent} sin ninguno de los dos. Cierres reconciliados {health.verified} · recuperados {health.recovered} · pendientes de revisión {health.pending}.</p>}
      {delay?<p>Archivo independiente · {research==='next'?'Señales al minuto 2:49':research?'V9 al minuto '+delay+' · Motores del minuto 5':'Señales emitidas tras '+delay+' minutos'} · Solo cierres de Coinbase</p>:<p>{audit?.balanced_fit?'Reentrenamiento con '+audit.balanced_fit.n+' muestras de Coinbase.':audit?.balanced_error?'Reentrenamiento pendiente de reintento.':'Preparando reentrenamiento.'} V6 equilibrado y Transformer equilibrado se evalúan en paralelo desde su primera emisión.</p>}
      <p>V7 en prueba · Hora 20 %, mercado 20 %, recientes 15 %, equilibrio 30 %, calidad 15 %. Se compara con V7 original sin cambiarlo.</p>
    </details>
  </section>
}
