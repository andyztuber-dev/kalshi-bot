import { useEffect, useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { Recovery, recentCoverage, type Coverage } from './CoinbaseRecovery'
import './v5.css'

type Model = 'base' | 'v5' | 'cat' | 'mix' | 'depth'
type Side = 'SUBE' | 'BAJA'
type Result = { start:number, end:number, made:number, reference:number, final:number|null,
  directions:Partial<Record<Model|'blend',Side>>, actual:Side|null, number:number|null, no_close?:boolean }
type Live = Result & { regime:number, momentum:number, cat_vote:Side, light_vote:Side,
  group:'disagree'|'close'|'clear',
  evidence:{n:number,hits:number,level:'positive'|'uncertain'|'collecting',low?:number,high?:number} }
type Score = {hits:number,n:number,base_hits:number,up:number,down:number,up_hits:number,down_hits:number}
type Short = Omit<Result,'directions'|'number'> & {direction:Side, cat:Side, light:Side, trained:number}
type ShortHistory = {live:Short|null,history:Short[],n:number,hits:number,pending:number,no_close:number}
type Blend = {
  first:number,total:number,n:number,hits:number,v5_hits:number,base_hits:number,
  pending:number,no_close:number,missing:number,
  live:{start:number,end:number,made:number,reference:number,direction:Side,v5:Side,base:Side}|null
}
const trials={xgb:'XGBoost',pressure:'Presión por volumen',three:'3 motores',four:'4 motores',five:'5 con DeepLOB'}
type TrialKey=keyof typeof trials
type TrialCall = {start:number,end:number,reference:number,made:number,combined_at:number|null,
  imbalance:number|null,actual:Side|null,directions:Partial<Record<TrialKey,Side>>}
type TrialStats={n:number,hits:number,v5_hits:number,paired:number,paired_hits:number,base_hits:number,blend_hits:number}
type Trials={stats:Record<TrialKey,TrialStats>,live:TrialCall|null,latest:TrialCall[]}
type AdaptiveKey='adaptive'|'hybrid_adaptive'|'tcn'|'lstm'|'flow'
type AdaptiveLive={start:number,end:number,made:number,reference:number,scores:Partial<Record<AdaptiveKey,number>>,
  components:Record<string,number>,weights:Record<string,number>,context:{regime:string,trend:string,volatility?:number,vol_ratio?:number},
  flow:{imbalance:number,volume:number,trades:number,cvd:number}|null,learning_n:number,flow_n:number}
type AdaptiveData={live:AdaptiveLive|null,stats:Record<AdaptiveKey,{n:number,hits:number,v5_hits:number,brier:number,v5_brier:number}>,
  flow_count:number,pending:number,missing:number,promotion:string}
type Dashboard = {
  adaptive?:AdaptiveData,sequence_validation?:{asof:number,samples:number,validation:Record<string,{n:number,hits:number,brier:number,neutral:number}>}
  trials?:Trials,trial_model?:string,trial_samples?:number
  server_at:number, updated:number, status:'ok'|'starting'|'stale', first:number,
  training:string,training_n?:number,annual:string,annual_n?:number,depth:string,
  goal:number,pairs:number,pending:number,missing:number,unmatched:number,completed:boolean,
  book_count:number,book_target:number,depth_samples:number,latest_book:number|null,
  depth_validation?:{n:number,hits:number,brier:number,neutral:number,v5_brier:number|null}|null
  live:Live|null,history:Result[],stats:Record<Model,Score>,issues:string[],
  v5_only:number,base_only:number
  coverage?:Coverage,no_close?:number
  recovery?:ShortHistory,hour_model?:string,hour_validation?:{n:number,hits:number}|null
  blend?:Blend
}
const names:Record<Model,string> = {base:'Híbrido actual',v5:'V5',cat:'CatBoost',mix:'30 y 365 días',depth:'DeepLOB'}
const models = Object.keys(names) as Model[]
const clock = (ts:number, seconds=false) => new Date(ts*1000).toLocaleTimeString('es-US',
  {hour:'2-digit',minute:'2-digit',...(seconds?{second:'2-digit'}:{}),hour12:true})
const dollars = new Intl.NumberFormat('en-US',{style:'currency',currency:'USD'})
const percent = (k:number,n:number) => n ? (100*k/n).toFixed(2).replace('.',',')+' %' : '—'
const count = (n:number) => n.toLocaleString('es-ES')
const fmt = (secs:number) => [Math.floor(secs/60),secs%60].map(n=>String(n).padStart(2,'0')).join(':')
const get = async ():Promise<Dashboard> => {
  const r=await fetch('/api/v5/status',{cache:'no-store'})
  if(!r.ok) throw new Error('Status unavailable')
  return r.json()
}
function Signal({value}:{value?:Side|null}) {
  return <span className={value==='SUBE'?'rise':value==='BAJA'?'fall':'muted'}>{value==='SUBE'?'↑ SUBE':value==='BAJA'?'↓ BAJA':'—'}</span>
}
function AdaptivePanel({d,primary,now}:{d:Dashboard,primary:Live|null,now:number}){
  const report=d.adaptive
  if(!report)return null
  const x=report.live
  const call=x&&primary&&x.start===primary.start&&x.reference===primary.reference&&x.made<=now&&now<x.end?x:null
  const keys:AdaptiveKey[]=['adaptive','hybrid_adaptive','tcn','lstm','flow']
  const labels={adaptive:'Consenso adaptativo',hybrid_adaptive:'Híbrido adaptativo',tcn:'TCN',lstm:'LSTM',flow:'Flujo de órdenes'}
  const sources:Record<string,string>={v5:'V5',hybrid:'Híbrido',xgb:'XGBoost',pressure:'Volumen',depth:'DeepLOB',tcn:'TCN',lstm:'LSTM',flow:'Flujo'}
  const direction=(p?:number):Side|undefined=>p==null?undefined:p>=.5?'SUBE':'BAJA'
  return <article className="v5blend">
    <div className="between"><h2>Consenso adaptativo · 15 min</h2><small>PRUEBA</small></div>
    {call?<><div className="v5big"><Signal value={direction(call.scores.adaptive)}/></div>
      <p>{clock(call.start)} – {clock(call.end)} · {dollars.format(call.reference)} · Fijada {clock(call.made,true)}</p>
      <div className="between"><span>Híbrido adaptativo</span><Signal value={direction(call.scores.hybrid_adaptive)}/></div>
      <p>Volatilidad {call.context.regime} · Tendencia {call.context.trend} · {Object.keys(call.weights).length} motores</p>
      <p>{call.flow?'Flujo real Coinbase · '+percent(Math.abs(call.flow.imbalance),1)+' '+(call.flow.imbalance>=0?'comprador':'vendedor'):'Flujo de órdenes sin cobertura completa'}</p>
    </>:<strong>{!primary?'Sin V5 principal vigente':now%900<60?'Calculando nuevas señales':'Próximo cálculo a las '+clock(primary.end)}</strong>}
    <details><summary>Precisión, pesos y validación</summary>
      <p>Los pesos se actualizan con los cierres previos conocidos. La calibración requiere al menos 100 resultados por motor. No hay filtro por confianza ni sustitución automática del V5.</p>
      {call&&<><h3>Pesos fijados para este intervalo</h3>{Object.entries(call.weights).map(([k,w])=><div className="counts" key={k}><span>{sources[k]??k}</span><Signal value={direction(call.components[k])}/><b>{percent(w,1)}</b></div>)}</>}
      <p>{report.flow_count} intervalos con flujo real registrado. El motor de flujo necesita al menos 100 cierres y 15 observaciones del grupo de presión.</p>
      <h3>Aciertos en vivo · mismos cierres que V5</h3>
      <div className="v5table"><table><thead><tr><th>Motor</th><th>Señal</th><th>Aciertos</th><th>Precisión</th><th>V5</th><th>Brier</th></tr></thead>
        <tbody>{keys.map(k=>{const s=report.stats[k];return <tr key={k}><td>{labels[k]}</td><td><Signal value={direction(call?.scores[k])}/></td>
          <td>{s.hits}/{s.n}</td><td>{percent(s.hits,s.n)}</td><td>{percent(s.v5_hits,s.n)}</td><td>{s.n?s.brier.toFixed(4):'—'}</td></tr>})}</tbody></table></div>
      <p>{report.pending} pendientes · {report.missing} sin cierre. Brier menor es mejor.</p>
      {d.sequence_validation&&<><h3>Validación histórica neural</h3>{Object.entries(d.sequence_validation.validation).map(([k,s])=><div className="counts" key={k}><span>{k.toUpperCase()}</span><span>{s.hits}/{s.n}</span><b>{percent(s.hits,s.n)}</b></div>)}
        <p>Entrenamiento y evaluación separados en el tiempo. Revisión semanal. No demuestra rentabilidad.</p></>}
    </details>
  </article>
}
function TrialPanel({d,primary,now}:{d:Dashboard,primary:Live|null,now:number}){
  const report=d.trials
  if(!report)return null
  const x=report.live
  const call=x&&primary&&x.start===primary.start&&x.reference===primary.reference&&
    x.made<=now&&now<x.end?x:null
  const keys=Object.keys(trials) as TrialKey[]
  const four=call?.directions.four
  const five=call?.directions.five
  const level=call?.imbalance
  const status=d.trial_model==='unavailable'?'Entrenamiento pendiente':
    d.trial_model!=='ready'?'Preparando datos':!primary?'Sin V5 principal vigente':
    now%900<60?'Esperando señales':'Próximo cálculo · '+clock(primary.end)
  return <article>
    <div className="between"><h2>Prueba en paralelo · 15 min</h2><small>SIMULACIÓN</small></div>
    <div className="between"><strong>4 motores</strong>{four?<Signal value={four}/>:<span>{status}</span>}</div>
    {five&&<div className="between"><strong>5 motores con DeepLOB</strong><Signal value={five}/></div>}
    {call?.combined_at&&<p>{clock(call.start)} – {clock(call.end)} · {dollars.format(call.reference)} · Fijada a las {clock(call.combined_at,true)}</p>}
    <p>V5, híbrido, XGBoost y presión por volumen. Cada uno pesa un 25 %.</p>
    <details><summary>Señales y aciertos por motor</summary>
      <p>La prueba de 3 excluye la presión por volumen. La de 5 añade DeepLOB a los cuatro cuando supera la validación. Los pesos son iguales en cada prueba.</p>
      <p>La presión se estima con precios y volumen de Coinbase. El desequilibrio del libro se mide aparte, antes del inicio.</p>
      <p>Libro de órdenes · {level==null?'Sin muestra para este intervalo':percent(Math.abs(level),1)+' '+(level>0?'a favor de compras':level<0?'a favor de ventas':'en equilibrio')}</p>
      <div className="v5table"><table><thead><tr><th>Prueba</th><th>Señal</th><th>Aciertos</th><th>Precisión</th><th>V5 en los mismos cierres</th></tr></thead>
      <tbody>{keys.map(k=>{const s=report.stats[k];return <tr key={k}>
        <td>{trials[k]}</td><td><Signal value={call?.directions[k]}/></td><td>{s.hits} / {s.n}</td>
        <td>{percent(s.hits,s.n)}</td><td>{percent(s.v5_hits,s.n)}</td>
      </tr>})}</tbody></table></div>
      <h3>Comparación con el híbrido y la combinación 50/50</h3>
      <p>Solo intervalos con las tres señales de cada fila y un cierre confirmado.</p>
      <div className="v5table"><table><thead><tr><th>Prueba</th><th>Cierres</th><th>Precisión</th><th>Híbrido</th><th>50/50</th></tr></thead>
      <tbody>{keys.map(k=>{const s=report.stats[k];return <tr key={k}>
        <td>{trials[k]}</td><td>{s.paired}</td><td>{percent(s.paired_hits,s.paired)}</td>
        <td>{percent(s.base_hits,s.paired)}</td><td>{percent(s.blend_hits,s.paired)}</td>
      </tr>})}</tbody></table></div>
      {report.latest.some(r=>r.end<=now)&&<div className="v5table"><table>
        <thead><tr><th>Inicio local</th>{keys.map(k=><th key={k}>{trials[k]}</th>)}<th>Cierre</th></tr></thead>
        <tbody>{report.latest.filter(r=>r.end<=now).map(r=><tr key={r.start}>
          <td>{clock(r.start)}</td>{keys.map(k=><td key={k}><Signal value={r.directions[k]}/></td>)}
          <td>{r.actual?<Signal value={r.actual}/>:'Sin confirmar'}</td>
        </tr>)}</tbody>
      </table></div>}
    </details>
  </article>
}
function BlendPanel({data,now,stale,backup,primary}:{
  data:Blend,now:number,stale:boolean,backup:boolean,primary:Live|null
}){
  const candidate=data.live
  const live=!stale&&candidate&&primary&&candidate.start===primary.start&&
    candidate.reference===primary.reference&&candidate.made<=now&&now<candidate.end?candidate:null
  const waiting=now>=data.first&&now%900<60
  const results:[string,number][]=[['Combinación',data.hits],['V5 principal',data.v5_hits],['Híbrido',data.base_hits]]
  return <article className="v5blend">
    <div className="between"><h2>V5 + Híbrido · 50/50</h2>
      {live?<b>{fmt(Math.ceil(live.end-now))}</b>:<small>SIMULACIÓN</small>}</div>
    {live?<><div className="v5big"><Signal value={live.direction}/></div>
      <p>{clock(live.start)} – {clock(live.end)} · {dollars.format(live.reference)}</p>
      <div className="between"><span>V5 principal</span><Signal value={live.v5}/></div>
      <div className="between"><span>Híbrido Coinbase</span><Signal value={live.base}/></div>
      <p>Fijada a las {clock(live.made,true)} · Solo simulación</p></>:
      <><strong>{stale?'Sin conexión reciente':now<data.first?'Primer cálculo a partir de las '+clock(data.first):
        backup?'En pausa durante el respaldo':waiting?'Esperando las dos señales':'Sin combinación en este intervalo'}</strong>
      <p>Se necesitan el V5 principal y el híbrido con el mismo precio inicial de Coinbase en el primer minuto.</p></>}
    <p>Se promedian las dos puntuaciones a partes iguales. La señal queda fija hasta el cierre.</p>
    <div className="compare">
      <h3>Aciertos en los mismos intervalos</h3>
      {data.n?results.map(([label,hits])=><div className="counts" key={label}>
        <span>{label}</span><span>{hits} / {data.n}</span><b>{percent(hits,data.n)}</b>
      </div>):<p>Aún no hay cierres confirmados para esta prueba.</p>}
      <p>{data.pending} pendientes · {data.missing} sin combinación · {data.no_close} sin cierre</p>
    </div>
  </article>
}
function Backup({d,live,coverage,now,next,waiting}:{
  d:Dashboard,live:Short|null,coverage:Coverage|null,now:number,next:number,waiting:boolean
}){
  const n=coverage?.consecutive??0
  const eta=coverage&&n?Math.max(next,Math.ceil((coverage.through+Math.max(0,60-n)*60)/900)*900):null
  const test=d.hour_validation
  return <article className="v5backup">
    <div className="between"><h2>V5 de respaldo · Experimental</h2>
      {live&&<b>{fmt(Math.max(0,Math.ceil(live.end-now)))}</b>}</div>
    {live?<><div className="v5big"><Signal value={live.direction}/></div>
      <p>{clock(live.start)} – {clock(live.end)} · Referencia {dollars.format(live.reference)}</p>
      <p>Fijada a las {clock(live.made,true)} con 60 minutos de Coinbase. Se mantiene hasta el cierre.</p>
      <div className="between"><span>CatBoost del respaldo</span><Signal value={live.cat}/></div>
      <div className="between"><span>LightGBM del respaldo</span><Signal value={live.light}/></div></>:
      <><strong>{d.hour_model!=='ready'?'Preparando el respaldo':waiting&&n>=59?'Comprobando el cierre de Coinbase':
        eta?'Primer cálculo posible a las '+clock(eta):'En espera de datos de Coinbase'}</strong>
      <p>{Math.min(60,n)} / 60 minutos consecutivos. Si los datos llegan a tiempo, se fija una dirección para los siguientes 15 minutos.</p></>}
    <p className="warn">Solo simulación · Sin ventaja demostrada.</p>
    {test&&<p>Prueba histórica de 7 días · {test.hits} / {test.n} aciertos ({percent(test.hits,test.n)}).</p>}
    <p>El respaldo se evalúa por separado y queda fuera de la comparación principal.</p>
  </article>
}
function BackupHistory({data}:{data:ShortHistory}){
  return <article><details>
    <summary>Historial del respaldo · {data.n?data.hits+' / '+data.n+' aciertos ('+percent(data.hits,data.n)+')':'Sin cierres confirmados'}</summary>
    <p>{data.pending} pendientes · {data.no_close} sin cierre confirmado · Hasta 16 intervalos recientes</p>
    <div className="v5table"><table><thead><tr><th>Inicio local</th><th>Respaldo</th><th>Resultado</th><th>Referencia</th><th>Cierre</th></tr></thead>
      <tbody>{data.history.map(h=><tr key={h.start}>
        <td>{new Date(h.start*1000).toLocaleDateString('es',{month:'short',day:'numeric'})} · {clock(h.start)}</td>
        <td><Signal value={h.direction}/></td>
        <td>{h.actual?<Signal value={h.actual}/>:h.no_close?'Sin cierre confirmado':'Pendiente'}</td>
        <td>{dollars.format(h.reference)}</td><td>{h.final==null?'—':dollars.format(h.final)}</td></tr>)}</tbody></table></div>
  </details></article>
}
function Confidence({live}:{live:Live}) {
  const e=live.evidence
  return <>
    <h3>Confianza de la señal</h3>
    <strong>{e.level==='collecting'?'En evaluación':e.level==='positive'?'Respaldo histórico favorable':'Sin ventaja clara'}</strong>
    <p>{live.group==='disagree'?'Los modelos discrepan.':live.group==='clear'?'Ambos coinciden.':'Coinciden con poco margen.'} {e.n>0?
      <>{e.hits} de {e.n} señales previas de igual dirección y grupo acertaron. Intervalo del 95 % de {percent(e.low!,1)} a {percent(e.high!,1)}.</>:
      'Aún no hay resultados previos de este grupo.'}</p>
    <p>Se necesitan 100 casos similares para valorar el respaldo. Es una medida del historial, no una garantía.</p>
  </>
}
export default function V5View(){
  const {data:d,isError,dataUpdatedAt}=useQuery({queryKey:['coinbase-v5'],queryFn:get,refetchInterval:5000,
    refetchOnWindowFocus:'always',retry:1,staleTime:0})
  const [tick,setTick]=useState(Date.now())
  useEffect(()=>{const id=window.setInterval(()=>setTick(Date.now()),1000);return ()=>clearInterval(id)},[])
  if(!d||d.status==='starting') return <main className="v5"><article>{isError?'Sin conexión. Reintentando…':'Preparando el experimento V5…'}</article></main>
  const now=d.server_at+Math.max(0,tick-dataUpdatedAt)/1000
  const stale=isError||d.status!=='ok'||now-d.updated>25
  const live=!stale&&d.live&&d.live.start<=now&&d.live.end>now?d.live:null
  const short=d.recovery?.live
  const backup=!stale&&!live&&short&&short.start<=now&&short.end>now?short:null
  const start=Math.floor(now/900)*900
  const next=Math.max(start+900,d.first)
  const waiting=!stale&&now>=d.first&&now-start<60
  const coverage=stale?null:recentCoverage(d,now)
  const recovering=coverage && coverage.consecutive<coverage.v5_need
  const ready=d.training==='ready'||d.training==='refresh'
  const status=stale?'Datos atrasados':backup?'Respaldo activo':recovering?'En recuperación':!coverage?'Verificando datos':ready?'En seguimiento':'Preparando datos'
  const bookStatus=d.depth==='trial'?'En prueba independiente':d.depth==='training'?'Entrenando':d.depth==='validation'?'Sin mejora en validación':'Recopilando profundidad'
  const issues:Record<string,string>={signal:'señal',training:'entrenamiento',annual:'historial anual',book:'libro de órdenes',
    results:'cierres',baseline:'híbrido actual',depth:'DeepLOB',status:'estado',coverage:'velas de Coinbase'}
  return <main className="v5"><div className="v5inner">
    <div className="v5head"><div><small>COINBASE · BTC/USD · 15 MIN</small><h1>Comparación V5</h1></div>
      <span className={'v5pill '+(stale||!coverage||recovering?'warn':'')}>{status}</span></div>
    {d.issues.length>0&&<p role="status" className="warn">Reintentando la conexión para {d.issues.map(k=>issues[k]||k).join(', ')}.</p>}
    {d.recovery&&!live&&(backup||recovering)&&<Backup d={d} live={backup} coverage={coverage} now={now} next={next} waiting={waiting}/>}
    <div className="v5grid">
      <article>
        <div className="between"><h2>V5 principal · Predicción fija</h2><b>{stale||(!live&&(recovering||!coverage||!ready))?'—':fmt(Math.max(0,Math.ceil((live?.end??next)-now)))}</b></div>
        {live?<><div className="v5big"><Signal value={live.directions.v5}/></div>
          <p>{clock(live.start)} – {clock(live.end)} · {dollars.format(live.reference)}</p>
          <div className="between"><span>CatBoost del V5</span><Signal value={live.cat_vote}/></div>
          <div className="between"><span>LightGBM del V5</span><Signal value={live.light_vote}/></div>
          <p>Volatilidad {live.regime>0?'alta':live.regime<0?'baja':'normal'} · {Math.abs(live.momentum)<.5?'Movimiento lateral':live.momentum>0?'Impulso alcista':'Impulso bajista'}</p>
          <p>Guardada a las {clock(live.made,true)} · Se conserva hasta el cierre.</p></>:
          <><strong>{stale?'Sin conexión reciente':recovering?'V5 principal en recuperación':!coverage?'Verificando Coinbase':!ready?'Preparando el modelo':waiting?'Comprobando la vela cerrada':'Esperando el próximo intervalo'}</strong>
          {recovering?<Recovery data={coverage} now={now}/>:
            <p>{stale?'Se oculta cualquier señal caducada.':!coverage||!ready?'Revisión automática en curso.':waiting?'El cálculo solo se admite en el primer minuto.':'Próximo cálculo a las '+clock(next)}</p>}
          <p>Solo datos de Coinbase. Las señales omitidas no se reconstruyen.</p></>}
      </article>
      {d.blend&&<BlendPanel data={d.blend} now={now} stale={stale} backup={!!backup} primary={live}/>}
    </div>
    <AdaptivePanel d={d} primary={live} now={now}/>
    <TrialPanel d={d} primary={live} now={now}/>
    {d.recovery&&d.recovery.history.length>0&&<BackupHistory data={d.recovery}/>}
    <article>
        <div className="between"><h2>Comparación original · V5 e híbrido</h2><b>{d.pairs} / {d.goal}</b></div>
        <progress value={d.pairs} max={d.goal} aria-label="Intervalos comparables resueltos"/>
        <strong>{d.completed?'Primer corte completado':'Comparando el híbrido y el V5'}</strong>
        <p>Solo cuentan los cierres con la misma hora y referencia inicial. Al llegar a {d.goal} se conserva la comparación y ningún modelo se sustituye automáticamente.</p>
        <div className="v5numbers">{[[d.pending,'Pendientes'],[d.missing,'Sin V5 principal'],[d.unmatched,'Sin pareja']].map(([v,k])=>
          <div key={k}><b>{v}</b><span>{k}</span></div>)}</div>
        {!!d.no_close&&<p className="warn">En revisión por falta de cierre · {d.no_close}. Solo los intervalos con cierre confirmado cuentan para el porcentaje.</p>}
    </article>
    <article>
      <h2>Resultados de Coinbase</h2>
      <div className="v5table"><table><thead><tr><th>Motor</th><th>Señal</th><th>Aciertos</th><th>Precisión</th><th>Al decir sube</th><th>Al decir baja</th><th>Híbrido en esos casos</th></tr></thead>
        <tbody>{models.map(k=>{const s=d.stats[k];return <tr key={k} className={k==='v5'?'focus':''}>
          <td>{names[k]}</td><td><Signal value={live?.directions[k]}/></td><td>{s.hits} / {s.n}</td>
          <td>{percent(s.hits,s.n)}</td><td>{s.up_hits} / {s.up}</td><td>{s.down_hits} / {s.down}</td>
          <td>{k==='base'?'—':percent(s.base_hits,s.n)}</td></tr>})}</tbody>
      </table></div>
      <p>Solo el V5 acertó en {d.v5_only} casos. Solo el híbrido acertó en {d.base_only}. La igualdad de precio cuenta como baja.</p>
    </article>
    <div className="v5grid">
      <article>{live?<Confidence live={live}/>:<><h3>Confianza de la señal</h3><p>Se calcula a partir de resultados anteriores de señales similares. Aparecerá con una señal vigente.</p></>}
        <p>V5 · {d.training_n?count(d.training_n)+' intervalos de entrenamiento':'Preparando 30 días de historial'}</p>
        <p>30 y 365 días · {d.annual==='ready'?'Modelo anual listo':count(d.annual_n??0)+' velas de 15 min recuperadas'}</p>
      </article>
      <article><h3>DeepLOB · Libro de órdenes</h3>
        <strong>{bookStatus}</strong>
        <p>{count(d.book_count)} / {count(d.book_target)} secuencias mínimas con cierre conocido.</p>
        {d.depth_validation&&<p>Evaluación cronológica · {d.depth_validation.hits}/{d.depth_validation.n} aciertos · Brier {d.depth_validation.brier.toFixed(4)}{d.depth_validation.v5_brier!=null?' frente a '+d.depth_validation.v5_brier.toFixed(4)+' de V5':''}.</p>}
        <p>Se toman 10 niveles por lado antes de cada intervalo. Una secuencia necesita 32 muestras recientes. DeepLOB solo emitirá su propia señal si supera la validación inicial.</p>
        <p>{d.latest_book?'Última muestra a las '+clock(d.latest_book,true):'Muestreo durante los 3 min 30 s previos al inicio.'}</p>
      </article>
    </div>
    <article><h2>Últimos intervalos</h2>
      {d.history.length===0?<p>Aún no hay registros. El historial empieza con la primera señal nueva.</p>:
        <div className="v5table"><table><thead><tr><th>Inicio local</th><th>V5</th><th>Híbrido</th><th>V5 + Híbrido</th><th>Resultado</th><th>Referencia</th><th>Cierre</th></tr></thead>
        <tbody>{d.history.map(h=><tr key={h.start}>
          <td>{new Date(h.start*1000).toLocaleDateString('es',{month:'short',day:'numeric'})} · {clock(h.start)}</td>
          <td><Signal value={h.directions.v5}/></td><td><Signal value={h.directions.base}/></td>
          <td><Signal value={h.directions.blend}/></td>
          <td>{h.actual?<Signal value={h.actual}/>:h.no_close?'Sin cierre confirmado':'Pendiente'}</td>
          <td>{dollars.format(h.reference)}</td><td>{h.final==null?'—':dollars.format(h.final)}</td></tr>)}</tbody></table></div>}
      <p>Solo simulación · Sin órdenes · Hora local · Última lectura a las {clock(d.updated,true)}</p>
    </article>
  </div></main>
}
