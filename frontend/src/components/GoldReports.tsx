import {useMemo,useState} from 'react'
import {useQuery} from '@tanstack/react-query'
import {goldNames as names} from './goldNames'
import {hourKey,hourLabel,hourlyRanking,type HourlyIndividual} from './hourlyPerformance'

type Entry={t:number;ref:number;final:number|null;scores:Record<string,number>;choices:Record<string,string>}
const selectors=['hour_selector','weighted_hour','historical_hour','v7']
const engines=Object.keys(names).filter(k=>!selectors.includes(k))
const dayFmt=new Intl.DateTimeFormat('sv-SE',{timeZone:'America/Chicago',year:'numeric',month:'2-digit',day:'2-digit'})
const clockFmt=new Intl.DateTimeFormat('es-US',{timeZone:'America/Chicago',hourCycle:'h23',hour:'2-digit',minute:'2-digit'})
const day=(t:number)=>dayFmt.format(t*1000)
const clock=(t:number)=>clockFmt.format(t*1000)
const pct=(h:number,n:number)=>n?(100*h/n).toFixed(2)+' %':'—'
const hit=(r:Entry,k:string)=>(r.scores[k]>=.5)===(r.final!>r.ref)
function stats(rows:Entry[],id:string){
 const a=rows.filter(r=>r.final!=null&&r.scores[id]!=null)
 return {id,n:a.length,hits:a.filter(r=>hit(r,id)).length}
}
const ids=Object.keys(names)
function Summary({rows,keys=ids}:{rows:Entry[],keys?:string[]}){
 return <div className="au-table"><table><thead><tr><th>Motor o selector</th><th>Cierres</th><th>Aciertos</th><th>Errores</th><th>Precisión</th></tr></thead>
 <tbody>{keys.map(id=>stats(rows,id)).map(({id,n,hits})=><tr key={id}><td>{names[id]}</td><td>{n}</td><td className="pro-up">{hits}</td><td className="pro-down">{n-hits}</td><td>{pct(hits,n)}</td></tr>)}</tbody></table></div>
}
function leaders(rows:Entry[]){
 const byHour=new Map<string,Entry[]>()
 for(const r of rows){
  const h=hourKey(r.t)
  if(!byHour.has(h))byHour.set(h,[])
  byHour.get(h)!.push(r)
 }
 const order=(a:{n:number,hits:number},b:{n:number,hits:number})=>b.hits/b.n-a.hits/a.n||b.n-a.n
 return Array.from(byHour,([hour,rs])=>engines.map(k=>({...stats(rs,k),hour})).filter(x=>x.n>=4).sort(order)[0]).filter(Boolean).sort(order).slice(0,5)
}
function lines(rows:Entry[],keys:string[],now:number){
 return rows.flatMap(r=>keys.filter(k=>r.scores[k]!=null).map(k=>[
 day(r.t),clock(r.t)+' – '+clock(r.t+900),new Date(r.t*1000).toISOString(),names[k],names[r.choices[k]]??'—',r.scores[k]>=.5?'SUBE':'BAJA',
 String(r.ref),String(r.final??'—'),r.final==null?(now<r.t+960?'Pendiente':'Sin cierre'):hit(r,k)?'Acierto':'Error']))
}
const fields=['Fecha','Chicago','Inicio UTC','Motor o selector','Motor elegido','Señal','Referencia','Cierre','Resultado']
function exportRows(data:string[][]){
 const csv=[fields,...data].map(a=>a.map(v=>'"'+v.split('"').join('""')+'"').join(',')).join('\r\n')
 const a=document.createElement('a')
 a.href=URL.createObjectURL(new Blob(['\ufeff'+csv],{type:'text/csv;charset=utf-8'}))
 a.download='XAU-USD-'+data[data.length-1][0]+'-'+data[0][0]+'.csv'
 a.click()
 setTimeout(()=>URL.revokeObjectURL(a.href),3000)
}
function Detail({items}:{items:string[][]}){
 const [page,set]=useState(0)
 const last=Math.max(0,Math.ceil(items.length/80)-1),p=Math.min(page,last)
 if(!items.length)return <p>Sin señales registradas en este período.</p>
 return <><div className="au-table"><table><thead><tr>{fields.map(k=><th key={k}>{k}</th>)}</tr></thead><tbody>
 {items.slice(p*80,p*80+80).map(a=><tr key={a[2]+a[3]}>{a.map((v,i)=><td key={i} className={v==='Acierto'||v==='SUBE'?'pro-up':v==='Error'||v==='BAJA'?'pro-down':''}>{v}</td>)}</tr>)}
 </tbody></table></div>{last>0&&<div className="au-tools"><button disabled={!p} onClick={()=>set(p-1)}>Anterior</button>{p+1} / {last+1}<button disabled={p===last} onClick={()=>set(p+1)}>Siguiente</button></div>}</>
}
export default function GoldReports({bars,start,now,report}:{bars?:number[][];start:number;now:number;report?:HourlyIndividual&{rows:Entry[],v8Samples?:number}}){
 const {data,isError}=useQuery<Entry[]>({queryKey:['gold-archive',start,report?.rows[0]?.t,report?.rows[0]?.scores.v7],queryFn:async()=>{
   const res=await fetch('/api/gold/archive',{cache:'no-store',signal:AbortSignal.timeout(15000)})
   if(!res.ok)throw Error()
   return res.json()
 },refetchInterval:60000})
 const [date,setDate]=useState(''),[hour,setHour]=useState(''),[motor,setMotor]=useState(''),[selected,setSelected]=useState('')
 const [prior,setPrior]=useState(false)
 const daily=useMemo(()=>{
  const days=new Map<string,Entry[]>()
  for(const r of data??[]){
   const key=day(r.t)
   if(!days.has(key))days.set(key,[])
   days.get(key)!.push(r)
  }
  return days
 },[data])
 const dates=Array.from(daily.keys())
 const chosen=selected||dates[0]
 const comparison=useMemo(()=>[chosen,dates[dates.indexOf(chosen)+1]].filter(Boolean).map(d=>({d,top:leaders(daily.get(d)??[])})),[chosen,daily])
 const filtered=useMemo(()=>(date?daily.get(date)??[]:data??[]).filter(r=>!hour||hourKey(r.t)===hour),[date,daily,data,hour])
 const keys=motor?[motor]:ids
 const items=useMemo(()=>lines(filtered,motor?[motor]:ids,now),[filtered,motor,Math.floor(now/60)])
 if(isError||!data?.length)return <section className="pro-card">{isError?'Reconectando con el archivo de oro…':'Esperando historial de oro…'}</section>
 const hourStart=Math.floor(start/3600)*3600-(prior?3600:0)
 const recent=data.filter(r=>r.t>=hourStart&&r.t<hourStart+3600&&r.t<start)
 const paired=data.filter(r=>r.final!=null&&selectors.every(k=>r.scores[k]!=null))
 const series=(bars??[]).filter(b=>b[0]<now-now%60).slice(-16)
 const complete=series.length===16&&series[15][0]===now-now%60-60&&series[15][0]-series[0][0]===900
 const returns=series.slice(1).map((b,i)=>Math.log(b[4]/series[i][4]))
 const mean=returns.reduce((a,b)=>a+b,0)/15
 const vol=Math.sqrt(returns.reduce((a,b)=>a+(b-mean)**2,0)/15)
 const best=hourlyRanking(report,hourKey(now)).filter(r=>engines.includes(r.id)&&r.n>=4).slice(0,3)
 return <>
 <div className="au-duo">
 <section className="pro-card"><h2>Mejores motores · {hourLabel(hourKey(now))}</h2>
 <p>Todos los días · Chicago · Mínimo 4 cierres · Orden ajustado por muestra</p>
 {best.map(({id,hits,n},i)=><div className="au-line" key={id}><b>{i+1}. {names[id]}</b><span>{hits} aciertos · {n-hits} errores</span><b className="pro-up">{pct(hits,n)}</b></div>)}
 {!best.length&&<p>Aún no hay cuatro cierres por motor en esta hora.</p>}
 <h2>Contexto del oro</h2>
 <p>{complete?'Variación en 15 min '+(100*Math.expm1(mean*15)).toFixed(3)+' % · Volatilidad por minuto '+(vol*100).toFixed(3)+' %':'Esperando 16 velas consecutivas de un minuto.'}</p>
 <h2>V8 Oro · experimental</h2><p>Variación del precio, volatilidad y diferencial de compra y venta de Swissquote. Compara 40 intervalos similares. Independiente de los selectores.</p>
 <div className="au-line"><b>{report?.v8Samples??0} muestras · mínimo 240</b><span>{report?.models.v8?.n??0} cierres propios</span></div>
 </section>
 <section className="pro-card"><h2>Comparación de selectores</h2><p>{paired.length} cierres comunes · Historial completo de oro</p><Summary rows={paired} keys={selectors}/></section>
 </div>
 <section className="pro-card"><h2>Cierres recientes · Chicago</h2>
 <div className="au-tools">{[false,true].map(b=><button key={String(b)} aria-pressed={prior===b} onClick={()=>setPrior(b)}>{b?'Hora anterior':'Hora actual'}</button>)} {day(hourStart)} · {clock(hourStart)} – {clock(hourStart+3600)}</div>
 <Detail key={hourStart} items={lines(recent,ids,now)}/></section>
 <section className="pro-card"><h2>Mejores horarios por día</h2>
 <div className="au-tools"><label>Día <select value={chosen} onChange={e=>setSelected(e.target.value)}>{dates.map(d=><option key={d}>{d}</option>)}</select></label></div>
 <p>Resultados de cada día registrado · Mínimo 4 cierres por motor y hora · Clasificados por precisión observada</p>
 <div className="au-duo">{comparison.map(({d,top})=><div key={d}><b>{d}</b>{!top.length&&<p>Sin muestras suficientes.</p>}{top.map(r=><div key={r.hour} className="au-line"><span>{hourLabel(r.hour)} · {names[r.id]}</span><b>{r.hits}/{r.n} · {pct(r.hits,r.n)}</b></div>)}</div>)}</div></section>
 <section className="pro-card"><h2>Historial de motores y selectores · XAU/USD</h2>
 <div className="au-tools">
 <select aria-label="Fecha" value={date} onChange={e=>setDate(e.target.value)}><option value="">Todas las fechas</option>{dates.map(d=><option key={d}>{d}</option>)}</select>
 <select aria-label="Hora" value={hour} onChange={e=>setHour(e.target.value)}><option value="">Todas las horas</option>{Array.from({length:24},(_,i)=>String(i).padStart(2,'0')).map(h=><option key={h} value={h}>{hourLabel(h)}</option>)}</select>
 <select aria-label="Motor" value={motor} onChange={e=>setMotor(e.target.value)}><option value="">Todos los motores</option>{ids.map(k=><option key={k} value={k}>{names[k]}</option>)}</select>
 <button disabled={!items.length} onClick={()=>exportRows(items)}>Descargar CSV</button></div>
 <p>{items.length} señales · {filtered.length} intervalos registrados · Solo cierres confirmados cuentan para la precisión.</p>
 <Summary rows={filtered} keys={keys}/><details><summary>Ver señales individuales</summary><Detail key={date+hour+motor} items={items}/></details></section>
 </>
}
