import {useResearch,settings,labels as selectorNames,researchRows,ResearchCards,Pairs,type Mode} from './ProResearch'
type ResearchProps={intro?:React.ReactNode;research?:Mode;onMode?:(mode:Mode)=>void;children?:React.ReactNode}
import MotorArchive,{type AuditStatus} from './MotorArchive'
import HistoryPanel from './HistoryPanel'
import MicrostructurePanel,{useMicrostructure} from './MicrostructurePanel'
import {useEffect,useMemo,useState,useRef} from 'react'
import {useQuery} from '@tanstack/react-query'
import {Trophy,Activity,ArrowDownRight,ArrowUpRight,Clock3,BarChart3,CheckCircle2} from 'lucide-react'
import {fetchBtcCandles,fetchLiveFeed,fetchHybridPrediction} from '../api'
import {BtcCandlestickChart} from './BtcCandlestickChart'
import CoinbaseSpotQuote from './CoinbaseSpotQuote'
import './pro.css'
import HourlyPerformance from './HourlyPerformance'
import HourlyDay from './HourlyDay'
import {sampleConfidence,hourKey,hourLabel,hourlyRanking,type HourlyIndividual} from './hourlyPerformance'

type Side='SUBE'|'BAJA'
type Stats={n:number;hits:number}
type Call={start:number;end:number;made:number;reference:number;directions:Record<string,Side|undefined>;actual:Side|null;final:number|null}
type AdaptiveCall={start:number;end:number;made:number;reference:number;components:Record<string,number>;scores:Record<string,number>;context:{regime:string;trend:string};flow:{imbalance:number;volume:number;trades:number}|null}
type V6Call={v6_bal?:number;transformer_bal?:number;start:number;end:number;made:number;reference:number;score:number;regime_score?:number;transformer_score?:number;mode:string;features:Record<string,number>}
type HourCall={start:number;end:number;made:number;reference:number;score:number;model:string;evidence:{mode:string;hour_n:number;global_n:number}}
type Four=Common & {v7:number}
type V7={live:(HourCall & {evidence:{context:{trend?:string;regime?:string}}})|null;stats:Stats;common:Four;trial30:Four;shadow:Record<string,{n:number;raw:number;adjusted:number}>}
type Status=AuditStatus & {observed?:number;comparison?:{n:number;pro:number;m3:number;m5:number};v7?:V7;historical_hour?:{live:(HourCall & {evidence:{rank:number;hour_hits:number;leader:string}})|null;stats:Stats;common:Common};trials?:{live:(Call & {combined_at:number|null})|null};weighted_hour?:{live:HourCall|null;stats:Stats;paired_original?:{n:number;weighted_hits:number;original_hits:number}};paired_audit?:{mismatches?:{reference:number;close:number};hourly_individual?:HourlyIndividual};hour_selector?:{live:HourCall|null;stats:Stats};status:string;server_at:number;updated:number;simulation:boolean;live:Call|null;history:Call[];stats:Record<string,Stats>;book_count:number;book_target:number;depth:string;v6?:{live:V6Call|null;stats:Stats;transformer_stats?:Stats;min_micro:number;coverage:Record<string,number>};adaptive?:{live:AdaptiveCall|null;stats:Record<string,Stats>};recovery?:{live:{start:number;end:number;made:number;reference:number;direction:Side}|null};blend?:{live:{start:number;end:number;made:number;reference:number;direction:Side}|null;n:number;hits:number}}
type Row={id:string;label:string;side?:Side;up?:number;stats?:Stats;hint?:string}
const cash=new Intl.NumberFormat('en-US',{style:'currency',currency:'USD'})
const pct=(n:number)=>new Intl.NumberFormat('es-US',{minimumFractionDigits:1,maximumFractionDigits:1}).format(100*n)+' %'
const usd=(n?:number|null)=>typeof n==='number'&&Number.isFinite(n)?cash.format(n):'—'
const localTime=(n:number)=>new Date(n*1000).toLocaleTimeString('es-US',{hour:'numeric',minute:'2-digit'})
const side=(p?:number):Side|undefined=>typeof p==='number'&&Number.isFinite(p)&&p>=0&&p<=1?p>=.5?'SUBE':'BAJA':undefined
const validScore=(p?:number)=>typeof p==='number'&&Number.isFinite(p)&&p>=0&&p<=1?p:undefined
const countdown=(n:number)=>[Math.floor(Math.max(0,n)/60),Math.max(0,n)%60].map(s=>String(s).padStart(2,'0')).join(':')
const read=async(delay:number):Promise<Status>=>{
  const r=await fetch(delay?'/api/v5/delay/'+delay+'/status':'/api/v5/status',{cache:'no-store',signal:AbortSignal.timeout(10000)})
  if(!r.ok)throw Error('Estado no disponible')
  return r.json()
}
const directionClass=(s?:Side)=>s==='SUBE'?'pro-up':s==='BAJA'?'pro-down':'pro-neutral'
function Direction({value}:{value?:Side}){return <span className={directionClass(value)}>{value==='SUBE'?<ArrowUpRight size={16}/>:value==='BAJA'?<ArrowDownRight size={16}/>:null}{value??'—'}</span>}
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

type Common={n:number;original:number;weighted:number;historical:number}
function Comparison({common,v7,mismatch,groups}:{groups?:Record<"old"|"all"|"trial",Four>;common?:Common;v7?:V7;mismatch?:{reference:number;close:number;pending_close?:number}}){
  const [view,setView]=useState<'all'|'trial'|'old'>('all')
  const group=groups?groups[view]:view==='old'?common:view==='trial'?v7?.trial30:v7?.common
  const labels={original:'Original',weighted:'70/20/10',historical:'Histórico',v7:'V7'}
  const keys:(keyof typeof labels)[]=['original','weighted','historical']
  if(view!=='old')keys.push('v7')
  const n=group?.n??0
  return <section className="pro-card selector-compare">
    <h2>Comparación de selectores</h2>
    <div style={{display:'flex',gap:6,flexWrap:'wrap',margin:'10px 0'}}>
      {(['all','trial','old'] as const).map((key,i)=><button key={key} type="button" aria-pressed={view===key} onClick={()=>setView(key)}
        style={{background:view===key?'#52e2e5':'#132237',color:view===key?'#061424':'#d6e5fa',border:'1px solid #314259',borderRadius:6,padding:'6px 9px',cursor:'pointer'}}>{['Los cuatro','Primeros 30 días','Tres anteriores'][i]}</button>)}
    </div>
    <small>{n?n+(n===1?' intervalo en común':' intervalos en común'):'Esperando el primer cierre en común'} · Coinbase</small>
    <table><thead><tr><th>Selector</th><th>Aciertos</th><th>Errores</th><th>Precisión</th></tr></thead>
    <tbody>{keys.map(key=>{
      const hits=(group as Four|undefined)?.[key]??0
      return <tr key={key}><th>{labels[key]}</th><td className="pro-up">{n?hits:'—'}</td>
        <td className="pro-down">{n?n-hits:'—'}</td><td>{n?pct(hits/n):'—'}</td></tr>
    })}</tbody></table>
    <small>Solo cierres compartidos por los {view==='old'?'tres':'cuatro'}, con la misma referencia.</small>
    {!groups&&<details style={{marginTop:12,fontSize:13,lineHeight:1.6,color:'#b9cbe4'}}>
      <summary style={{cursor:'pointer'}}>Control de calidad · V7</summary>
      <p>35 % hora de Chicago · 25 % tendencia y volatilidad · 20 % últimos 20 · 10 % equilibrio SUBE/BAJA · 10 % calidad de probabilidades.</p>
      {mismatch&&<p>Auditoría de motores en 30 días · Diferencias de apertura {mismatch.reference} · Diferencias de cierre originales {mismatch.close} · Por verificar {mismatch.pending_close??"—"}</p>}
      <p>Pruebas paralelas de recalibración · Aciertos sobre cierres nuevos</p>
      {Object.entries(v7?.shadow??{}).map(([k,r])=><p key={k}>{selectorNames[k]??k} · Original {r.raw}/{r.n} · Ajustado {r.adjusted}/{r.n}</p>)}
      {!Object.keys(v7?.shadow??{}).length&&<p>Esperando cierres de prueba.</p>}
    </details>}
  </section>
}
export default function ProView({timed=false,initialDelay=3,onDelay,...props}:ResearchProps&{timed?:boolean;initialDelay?:number;onDelay?:(m:number)=>void}){
  const [mode,choose]=useState(initialDelay)
  return <Forecast {...props} key={timed?mode:0} delay={timed?mode:0} choose={onDelay??choose}/>
}
function Forecast({delay,choose,research,onMode,children,intro}:ResearchProps&{delay:number;choose:(v:number)=>void}){
  const exp=useResearch(research)
  const micro=useMicrostructure(!delay)
  const q=useQuery({queryKey:['coinbase-v5',delay],queryFn:()=>read(delay),refetchInterval:delay?3000:5000,retry:1})
  const hybrid=useQuery({enabled:!delay,queryKey:['coinbase-hybrid'],queryFn:()=>fetchHybridPrediction('coinbase'),refetchInterval:5000,retry:1})
  const quote=useQuery({queryKey:['btc-live-fallback'],queryFn:fetchLiveFeed,refetchInterval:1000,retry:false})
  const [interval,setIntervalView]=useState<'1m'|'5m'|'15m'>('15m')
  const candles=useQuery({queryKey:['btc-candles',interval,'1d'],queryFn:()=>fetchBtcCandles(interval,'1d'),refetchInterval:15000,retry:1})
  const [voteGroup,setVoteGroup]=useState<'up'|'down'|'wait'|null>(null)
  const [focus,setFocus]=useState(research==='next'?'weighted':research?'v9':'weighted_hour')
  const [engineView,setEngineView]=useState<'hours'|'engines'>('hours')
  const [chartTarget,setChartTarget]=useState<'kalshi'|'coinbase'>('kalshi')
  const [tick,setTick]=useState(Date.now())
  useEffect(()=>{const id=window.setInterval(()=>setTick(Date.now()),1000);return()=>window.clearInterval(id)},[])
  const d=q.data
  const now=research&&exp.data?exp.data.server+Math.max(0,tick-exp.dataUpdatedAt)/1000:d?d.server_at+Math.max(0,tick-q.dataUpdatedAt)/1000:tick/1000
  const start=Math.floor(now/900)*900,end=start+900
  const time=delay||research?(n:number)=>new Date(n*1000).toLocaleTimeString('es-US',{timeZone:'America/Chicago',hour:'numeric',minute:'2-digit',second:research==='next'?'2-digit':undefined}):localTime
  const due=start+(research?settings[research].seconds:delay*60)
  const compare=d?.comparison
  const fresh=!!d&&!q.isError&&d.status==='ok'&&now-d.updated<=25
  const ready=research?!!exp.data&&!exp.isError&&now-exp.data.updated<=25:fresh
  const point=ready&&exp.data?.live?.t===start&&exp.data.live.made<=now?exp.data.live:null
  const hourly=research?exp.data?.hourly:d?.paired_audit?.hourly_individual
  const waitUntil=due+(research==='next'?3:45)
  const live=fresh&&d.live&&d.live.start===start&&d.live.end===end&&d.live.made<=now?d.live:null
  const a=d?.adaptive?.live
  const adaptive=live&&a&&a.start===live.start&&a.end===live.end&&a.reference===live.reference&&a.made<=now?a:null
  const fallback=fresh&&!live&&d?.recovery?.live?.start===start&&d.recovery.live.end===end&&d.recovery.live.made<=now?d.recovery.live:null
  const h=hybrid.data
  const matchH=delay===0&&!hybrid.isError&&h?.status==='ok'&&h.reference_time===start&&h.due===end&&h.horizon_seconds===900&&typeof h.generated_at==='number'&&h.generated_at>=start&&h.generated_at<start+60&&h.generated_at<=now
  const hscore=matchH?validScore(h?.prediction?.up==null?undefined:h.prediction.up/100):undefined
  const blend=fresh&&live&&d?.blend?.live?.start===start&&d.blend.live.end===end&&d.blend.live.reference===live.reference&&d.blend.live.made<=now?d.blend.live:null
  const v6=fresh&&d?.v6?.live?.start===start&&d.v6.live.end===end&&d.v6.live.made<=now?d.v6.live:null
  const hourCandidate=d?.hour_selector?.live
  const hourSelection=fresh&&hourCandidate?.start===start&&hourCandidate.end===end&&hourCandidate.made<=now?hourCandidate:null
  const weightedCandidate=d?.weighted_hour?.live
  const weightedSelection=fresh&&weightedCandidate?.start===start&&weightedCandidate.end===end&&weightedCandidate.made<=now?weightedCandidate:null
  const hc=d?.historical_hour?.live
  const historical=fresh&&hc?.start===start&&hc.end===end&&hc.made>=start&&hc.made<=now&&hc.made<start+delay*60+60?hc:null
  const vc=d?.v7?.live
  const v7=fresh&&vc?.start===start&&vc.end===end&&vc.made>=start&&vc.made<=now&&vc.made<start+delay*60+60?vc:null
  const v7Stats=d?.v7?.stats
  const v7Name=v7?(selectorNames[v7.model]??v7.model):''
  const historicStats=d?.historical_hour?.stats
  const historicModel=historical?(selectorNames[historical.model]??historical.model):''
  const weightedStats=d?.weighted_hour?.stats
  const weightedPair=d?.weighted_hour?.paired_original
  const score=(k:string)=>validScore(adaptive?.scores[k])
  const raw=(k:string)=>validScore(adaptive?.components[k])
  const trial=d?.trials?.live
  const trials=live&&trial&&trial.start===start&&trial.end===end&&trial.made<=now&&trial.reference===live.reference?trial:null
  const combined=trials&&trials.combined_at!=null&&trials.combined_at>=start&&trials.combined_at<=now?trials.directions:undefined
  const microLive=!delay&&!micro.isError&&micro.data?.live&&micro.data.live.start===start&&micro.data.live.end===end&&micro.data.live.made<=now?micro.data.live:null
  const originalRows:Row[]=[
    {id:'weighted_hour',label:'Selector 70/20/10 · horario',side:side(weightedSelection?.score),up:validScore(weightedSelection?.score),stats:weightedStats,hint:weightedSelection?'Motor: '+(selectorNames[weightedSelection.model]??weightedSelection.model)+' · Prueba · no vota':'Prueba · no vota'},
    {id:'v6',label:selectorNames.v6,side:side(v6?.score),up:validScore(v6?.score),stats:d?.v6?.stats,hint:v6?.mode==='micro'?'Prueba · flujo validado':'Prueba · atención de precio'},
    {id:'hour_selector',label:'Selector horario experimental',side:side(hourSelection?.score),up:validScore(hourSelection?.score),stats:d?.hour_selector?.stats,hint:hourSelection?'Motor: '+(selectorNames[hourSelection.model]??hourSelection.model)+' · '+hourSelection.evidence.hour_n+' cierres en esta hora · no vota':'Prueba · no vota'},
    {id:'v5',label:selectorNames.v5,side:live?.directions.v5,up:raw('v5'),stats:d?.stats?.v5},
    {id:'transformer',label:selectorNames.transformer,side:side(v6?.transformer_score),up:validScore(v6?.transformer_score),stats:d?.v6?.transformer_stats,hint:'Prueba independiente'},
    {id:'hybrid',label:selectorNames.hybrid,side:delay?side(raw('hybrid')):(side(hscore)??live?.directions.base),up:hscore??raw('hybrid'),stats:d?.stats?.base},
    {id:'adaptive',label:selectorNames.adaptive,side:side(score('adaptive')),up:score('adaptive'),stats:d?.adaptive?.stats?.adaptive,hint:'Prueba'},
    {id:'hybrid_adaptive',label:selectorNames.hybrid_adaptive,side:side(score('hybrid_adaptive')),up:score('hybrid_adaptive'),stats:d?.adaptive?.stats?.hybrid_adaptive,hint:'Prueba'},
    {id:'blend',label:selectorNames.blend,side:blend?.direction,stats:d?.blend,hint:'Prueba'},
    {id:'tcn',label:selectorNames.tcn,side:side(score('tcn')),up:score('tcn'),stats:d?.adaptive?.stats?.tcn,hint:'Prueba'},
    {id:'lstm',label:selectorNames.lstm,side:side(score('lstm')),up:score('lstm'),stats:d?.adaptive?.stats?.lstm,hint:'Prueba'},
    {id:'xgb',label:selectorNames.xgb,side:side(raw('xgb')),up:raw('xgb'),hint:'Prueba'},
    {id:'pressure',label:selectorNames.pressure,side:side(raw('pressure')),up:raw('pressure'),hint:'Prueba'},
    {id:'depth',label:selectorNames.depth,side:live?.directions.depth,up:raw('depth'),stats:d?.stats?.depth,hint:live?.directions.depth?'Prueba':d?.depth==='trial'?'Sin muestra':d?.book_target?d.book_count+' / '+d.book_target:'Esperando'},
    ...(fallback?[{id:'backup',label:selectorNames.backup,side:fallback.direction,hint:'Prueba'}]:[])
  ]
  // Count only the same current-window signals that are displayed below.
  // Dependent ensembles are counted as rows, not independent probabilities.
  const baseVotes=originalRows.filter(r=>r.id!=='hour_selector'&&r.id!=='weighted_hour')
  // Extra rows are for display only. Keep the original electorate unchanged.
  const catalog:Row[]=[
    ...originalRows.slice(0,3),
    {id:'historical_hour',label:'Histórico 100 % por hora',side:side(historical?.score),
      up:historical?.model==='backup'?undefined:validScore(historical?.score),stats:historicStats,
      hint:historical?'Motor: '+historicModel+' · no vota':'Sin señal · no vota'},
    {id:'v7',label:'V7 adaptativo',side:side(v7?.score),up:validScore(v7?.score),stats:v7Stats,
      hint:v7?'Motor: '+v7Name+' · no vota':'Sin señal · no vota'},
    ...originalRows.slice(3),
    ...(!delay?[{id:'microstructure',label:'V8 · Microestructura',side:side(microLive?.score),up:validScore(microLive?.score),stats:micro.data?.stats,hint:'Experimental · no vota'}]:[]),
    {id:'v6_bal',label:selectorNames.v6_bal,side:side(v6?.v6_bal),up:validScore(v6?.v6_bal),hint:'Prueba independiente · no vota'},
    {id:'transformer_bal',label:selectorNames.transformer_bal,side:side(v6?.transformer_bal),up:validScore(v6?.transformer_bal),hint:'Prueba independiente · no vota'},
    {id:'regime_candidate',label:selectorNames.regime_candidate,side:side(v6?.regime_score),up:validScore(v6?.regime_score)},
    {id:'cat',label:selectorNames.cat,side:live?.directions.cat},
    {id:'mix',label:selectorNames.mix,side:live?.directions.mix},
    {id:'flow',label:selectorNames.flow,side:side(score('flow')),up:score('flow')},
    ...['three','four','five'].map(id=>({id,label:selectorNames[id],side:combined?.[id]})),
    ...(!fallback?[{id:'backup',label:selectorNames.backup}]:[])
  ]
  const rows:Row[]=research?researchRows(research,exp.data,point):catalog.map(r=>{
    const direction=r.id==='xgb'||r.id==='pressure'?trials?.directions[r.id]??r.side:r.side
    const stats=d?.paired_audit?.hourly_individual?.models?.[r.id]??r.stats
    const hint=r.hint??(!direction?'Sin señal':baseVotes.some(v=>v.id===r.id)?undefined:'Prueba · no vota')
    return {...r,stats,side:direction,hint,up:delay?(r.up??raw(r.id)):r.up}
  })
  const votingRows=!research?baseVotes:research==='next'?rows:rows.filter(r=>['v6','transformer','tcn','lstm','cat','v5','xgb','hybrid','flow'].includes(r.id))
  const voteGroups=[
    {id:'up',title:'SUBEN',signal:'↑ SUBE',icon:<ArrowUpRight size={18} aria-hidden="true"/>,motors:votingRows.filter(r=>r.side==='SUBE')},
    {id:'down',title:'BAJAN',signal:'↓ BAJA',icon:<ArrowDownRight size={18} aria-hidden="true"/>,motors:votingRows.filter(r=>r.side==='BAJA')},
    {id:'wait',title:'SIN SEÑAL',signal:'Sin señal',icon:null,motors:votingRows.filter(r=>r.side!=='SUBE'&&r.side!=='BAJA')}
  ] as const
  const opened=voteGroups.find(group=>group.id===voteGroup)
  const selected=rows.find(r=>r.id===focus)??rows[0]
  const selectedRef=research?point?.ref:selected.id==='v7'?v7?.reference:selected.id==='historical_hour'?historical?.reference:selected.id==='weighted_hour'?weightedSelection?.reference:selected.id==='hour_selector'?hourSelection?.reference:(selected.id==='v6_bal'||selected.id==='transformer_bal'||selected.id==='v6'||selected.id==='transformer'||selected.id==='regime_candidate')?v6?.reference:selected.id==='hybrid'&&matchH?h?.reference_price:selected.id==='backup'?fallback?.reference:live?.reference
  const selectedUp=selected.side&&side(selected.up)===selected.side?selected.up:undefined
  const actualQuote=quote.data
  const qnow=actualQuote?actualQuote.server_at+Math.max(0,tick-quote.dataUpdatedAt)/1000:now
  const spot=actualQuote&&!quote.isError&&actualQuote.spot_fresh&&typeof actualQuote.spot_trade_at==='number'&&qnow-actualQuote.spot_trade_at>=0&&qnow-actualQuote.spot_trade_at<=12?actualQuote.spot:null
  // Market quote is display-only. Never pass it to a prediction or select a signal from it.
  const candidate=actualQuote?.market
  const marketOpen=Date.parse(candidate?.open_time??'')/1000
  const marketClose=Date.parse(candidate?.close_time??'')/1000
  const marketAge=qnow-(actualQuote?.market_observed_at??0)
  const market=actualQuote&&!quote.isError&&actualQuote.market_fresh&&candidate&&
    candidate.ticker.startsWith('KXBTC15M-')&&Number.isFinite(candidate.floor_strike)&&candidate.floor_strike>0&&
    marketAge>=0&&marketAge<=15&&marketOpen<=qnow&&qnow<marketClose&&marketClose-marketOpen===900?candidate:null
  // The last confirmed strike is metadata, not a live quote. Keep it only
  // until its own closing time, and mark it explicitly as disconnected.
  const savedTarget=actualQuote?.kalshi_target
  const savedOpen=Date.parse(savedTarget?.open_time??'')/1000
  const savedClose=Date.parse(savedTarget?.close_time??'')/1000
  const confirmedAge=qnow-(savedTarget?.confirmed_at??0)
  const cachedTarget=savedTarget&&savedTarget.ticker.startsWith('KXBTC15M-')&&
    Number.isFinite(savedTarget.floor_strike)&&savedTarget.floor_strike>0&&confirmedAge>=0&&confirmedAge<=900&&
    savedOpen<=qnow&&qnow<savedClose&&savedClose-savedOpen===900?savedTarget:null
  const target=market??cachedTarget
  const targetClose=market?marketClose:savedClose
  const targetCached=!!target&&!market
  const displayedTarget=chartTarget==='kalshi'?target?.floor_strike:selected.side?selectedRef:undefined
  const displayedLabel=chartTarget==='kalshi'?(targetCached?'Objetivo Kalshi (confirmado)':'Objetivo Kalshi'):'Referencia Coinbase' 
  const bars=useMemo(()=>Array.isArray(candles.data)?candles.data.filter(c=>Number.isFinite(c.close)&&Number.isFinite(c.time)&&c.close>0).slice(-100):[],[candles.data])
  const last=bars[bars.length-1]
  const candlePeriod=interval==='1m'?60:interval==='5m'?300:900
  const chartStale=candles.isError||!last||now-last.time>candlePeriod+120
  const hist=research?(exp.data?.history??[]).filter(x=>x.signals.v5?.actual!=null).map(x=>({start:x.t,actual:x.signals.v5.actual?'SUBE':'BAJA',directions:{v5:x.signals.v5.signal?'SUBE':'BAJA'}})).reverse():(d?.history??[]).filter(x=>x.end<=now&&x.final!=null&&x.actual&&x.directions.v5).slice(0,20).reverse()
  const hits=hist.filter(x=>x.actual===x.directions.v5).length
  const flow=adaptive?.flow
  const buy=flow&&Number.isFinite(flow.imbalance)&&Math.abs(flow.imbalance)<=1?(1+flow.imbalance)/2:undefined
  return <main className="pro-shell"><div className="pro-wrap" style={research?{gridTemplateColumns:"minmax(0,1fr)"}:undefined}>
    {intro}
    {!!delay&&<section className="pro-card" style={{display:'grid',gap:12}}>
      <div style={{display:'flex',gap:10,alignItems:'center',flexWrap:'wrap'}}>
        <b>Observación inicial</b>
        {[3,5].map(m=><button key={m} aria-pressed={m===delay} onClick={()=>choose(m)}
          style={{padding:'10px 14px',borderRadius:8,background:m===delay?'#62ebd4':'#172841',color:m===delay?'#06232a':'#e0ecff',fontWeight:700,cursor:'pointer'}}>
          {m} min · quedan {15-m} min</button>)}
      </div>
      <div style={{display:'flex',flexWrap:'wrap',gap:12,color:'#a8c2da'}}>
        <span>Chicago · Inicio {time(start)}</span><b style={{color:'#74e8ea'}}>Señal {time(due)}</b><span>Cierre {time(end)}</span>
      </div>
      <strong aria-live="polite">{!fresh?'Conectando con Coinbase…':live?'Señal fija desde '+time(live.made)+' · BTC al minuto '+delay+' '+usd(d?.observed):now<due?'Observando · '+countdown(Math.ceil(due-now))+' para la señal':now<due+45?'Confirmando vela de Coinbase…':'Sin señal en este intervalo'}</strong>
      <small>Prueba independiente · Los puntajes de apertura se ajustan con el movimiento y la volatilidad de Coinbase. La referencia sigue siendo la del inicio.</small>
      <div style={{borderTop:'1px solid #2a394a',paddingTop:10}}>
        <b>Selector 70/20/10 · {compare?.n??0} cierres comunes</b>
        <div style={{display:'flex',gap:16,flexWrap:'wrap',marginTop:8}}>
          {(['pro','m3','m5'] as const).map((k,i)=><span key={k}>{['Panel Pro','3 min','5 min'][i]} <b style={{color:'#76dfe2'}}>{compare?.n?compare[k]+'/'+compare.n+' · '+pct(compare[k]/compare.n):'—'}</b></span>)}
        </div>
      </div>
    </section>}
    <div className="pro-heading"><div><span className="pro-eyebrow"><Activity size={14}/> COINBASE · BTC/USD</span><h1>{research?settings[research].name:delay?'Pro · '+delay+' minutos':'Panel de predicción'}</h1></div><span className={'pro-status '+(ready?'ready':'')}><i/>{ready?'Datos actualizados':d?'Reconectando':'Conectando'}</span></div>
    {research&&<section className="pro-card" style={{display:'grid',gap:10}}>
      <div className="pro-day-tabs" style={{flexWrap:'wrap'}}>
        {research!=='next'&&(['a','b','c'] as const).map(k=><button key={k} aria-pressed={research===k} onClick={()=>{setFocus('v9');onMode?.(k)}}>{settings[k].name} · {settings[k].seconds/60} min</button>)}
        <button onClick={()=>document.getElementById('research-more')?.scrollIntoView()}>{research==='next'?'Detalle de ciclos':'Fuentes externas y laboratorio'}</button>
      </div>
      <small>Chicago · {research==='next'?'Análisis desde '+time(start-900)+' · ':''}Referencia {time(start)} · Señal {time(due)} · Cierre {time(end)}</small>
      <b style={{color:'#74e8ea'}}>{!ready?'Conectando…':point?'BTC al corte '+usd(point.price)+' · Referencia '+usd(point.ref):now<due?'Observando · '+countdown(Math.ceil(due-now))+' para la señal':now<waitUntil?'Confirmando datos…':'Sin registro en este intervalo'}</b>
      <small>{research==='next'?'Votos de motores y selectores al minuto 2:49':'Votos de los 9 motores del minuto 5 · Solo V9 se evalúa al minuto '+settings[research].seconds/60}</small>
    </section>}
    <section className="pro-card pro-votes" aria-label="Resumen de señales de todos los motores">
      <div className="pro-votes-title"><h2>Votos de los motores</h2><small>{time(start)} – {time(end)}</small></div>
      <div className="pro-votes-counts">
        {voteGroups.map(({id,title,icon,motors})=>
          <button type="button" key={id} className={'pro-vote pro-vote-'+id}
            aria-expanded={voteGroup===id} aria-controls="pro-vote-details"
            onClick={()=>setVoteGroup(current=>current===id?null:id)}>
            <span>{icon}{title}</span><strong>{motors.length}</strong>
          </button>)}
      </div>
      <div id="pro-vote-details" hidden={!opened} aria-live="polite">
        {opened && (opened.motors.length
          ? <ul className={'pro-vote-list pro-vote-'+opened.id} aria-label={opened.title}>
              {opened.motors.map(motor=><li key={motor.id}><span>{motor.label}</span><b>{opened.signal}</b></li>)}
            </ul>
          : <small>Ningún motor en este grupo para este intervalo.</small>)}
      </div>
      <div className="pro-votes-foot"><small>{voteGroups[0].motors.length+voteGroups[1].motors.length} de {votingRows.length} con señal vigente</small><small>Conteo de señales, no probabilidad</small></div>
    </section>
    <section className="pro-hero pro-card" aria-label="Predicción de 15 minutos">
      <div className="pro-period"><small>INTERVALO DE 15 MIN</small><b>{time(start)} – {time(end)}</b><span>{selected.label}</span></div>
      <div className="pro-main-signal"><span className={directionClass(selected.side)}>{selected.side??((delay||research)&&ready&&(point||now>=waitUntil)?'SIN SEÑAL':'EN ESPERA')}</span><small>{selected.side?selectedRef?'Referencia '+usd(selectedRef):'Señal vigente':'Sin señal vigente'}</small></div>
      <div className="pro-estimates"><div><small>SUBE</small><strong className="pro-up">{selectedUp===undefined?'—':pct(selectedUp)}</strong></div><div><small>BAJA O IGUAL</small><strong className="pro-down">{selectedUp===undefined?'—':pct(1-selectedUp)}</strong></div><span>Puntajes del modelo, no garantía</span></div>
      <div className="pro-clock"><small><Clock3 size={14}/> CIERRE DEL INTERVALO</small><strong>{countdown(Math.ceil(end-now))}</strong></div>
    </section>
    <BestHours rows={rows} start={start} end={end} now={now} data={hourly} fresh={ready} onOpen={()=>{
      setEngineView('hours')
      requestAnimationFrame(()=>document.getElementById('pro-hours')?.scrollIntoView({block:'start'}))
    }}/>
    <div className="pro-workspace">
      <div className="pro-chart-stack" style={{gridArea:'chart',display:'flex',flexDirection:'column',gap:14,minWidth:0,alignSelf:'stretch'}}>
      <section className="pro-card pro-chart" style={{flexShrink:0}}><div className="pro-card-head"><div><h2>Bitcoin / USD</h2><small>Velas y volumen · Coinbase</small></div><div className="pro-tabs">{(['1m','5m','15m'] as const).map(t=><button key={t} type="button" aria-pressed={interval===t} onClick={()=>setIntervalView(t)}>{t}</button>)}</div></div>
        <div className="pro-target-tabs" aria-label="Línea de referencia de la gráfica"><button type="button" aria-pressed={chartTarget==='kalshi'} onClick={()=>setChartTarget('kalshi')}>Objetivo Kalshi</button><button type="button" aria-pressed={chartTarget==='coinbase'} onClick={()=>setChartTarget('coinbase')}>Referencia Coinbase</button></div>
        {chartStale&&<p className="pro-notice" role="status">{bars.length?'Historial de velas atrasado':'Esperando velas de Coinbase'}</p>}
        <div className="pro-chart-body" style={{flex:"0 0 auto"}}><BtcCandlestickChart liveBtc candles={bars} viewKey={interval} showPatterns={false} targetPrice={displayedTarget} targetLabel={displayedLabel}/></div>
        <div className="pro-chart-footer"><span>Velas y volumen de Coinbase · gráfico UTC</span><span>Última vela ({delay||research?'Chicago':'local'}): {last?time(last.time):'—'}</span></div>
      </section>
      <section id="pro-hours" style={{overflowY:"auto",maxHeight:820,flex:"1 0 auto"}} className="pro-card pro-engines"><div className="pro-card-head"><h2>{engineView==='hours'?'Rendimiento por horario':'Motores de predicción'}</h2><small>{engineView==='hours'?'Historial por hora':'Elige uno para ver su señal'}</small></div>
        <div className="pro-day-tabs" aria-label="Vista de resultados"><button type="button" aria-pressed={engineView==='hours'} onClick={()=>setEngineView('hours')}>24 horas</button><button type="button" aria-pressed={engineView==='engines'} onClick={()=>setEngineView('engines')}>Motores en vivo</button></div>
        {engineView==='hours'?<HourlyDay now={now} data={hourly} fresh={ready}/>:<>
        <div className="pro-engine-labels"><span>Motor</span><span>Dirección</span><span>Acierto registrado*</span></div>
        {rows.map(r=><button className="pro-engine" type="button" key={r.id} aria-pressed={selected.id===r.id} onClick={()=>setFocus(r.id)}><span><b>{r.label}</b>{r.hint&&<small>{r.hint}</small>}</span><Direction value={r.side}/><span className="pro-result">{r.stats?.n?pct(r.stats.hits/r.stats.n):'—'}<small>{r.stats?.n?r.stats.hits+'/'+r.stats.n+' · '+(r.stats.n-r.stats.hits)+(r.stats.n-r.stats.hits===1?' error':' errores'):'Sin cierres'}</small></span></button>)}
        <p>* Aciertos sobre cierres de todos los días. Cada motor tiene su propio historial. El guion indica que no hay señal vigente.</p></>}
      </section>
      </div>
      <section className="pro-card pro-market" aria-label="Cotización Coinbase y contrato Kalshi">
        <CoinbaseSpotQuote fallbackPrice={spot} fallbackEventAt={actualQuote?.spot_trade_at} fallbackSource={actualQuote?.spot_source} serverAt={actualQuote?.server_at} responseAt={quote.dataUpdatedAt}/>
        <div className="pro-target-section">
          <h2>PRECIO OBJETIVO KALSHI</h2><strong className="pro-strike">{usd(target?.floor_strike)}</strong>
          <small>TIEMPO PARA EL CIERRE DEL CONTRATO</small>
          <strong className={'pro-contract-clock '+(target&&targetClose-qnow<=60?'pro-down':'')}>{target?countdown(Math.ceil(targetClose-qnow)):'—'}</strong>
          {targetCached&&<small className="pro-market-wait" role="status">Reconectando Kalshi · último objetivo confirmado</small>}
          {!target&&<small className="pro-market-wait" role="status">Reconectando Kalshi · esperando objetivo del contrato vigente</small>}
        </div>
        {research?<ResearchCards mode={research} data={exp.data} live={point} start={start} now={now}/>:<>
        <div className="pro-fixed-section"><h2>BTC · SELECTOR HORARIO 70/20/10 · PRUEBA</h2><span>{time(start)} – {time(end)}{weightedSelection?' · Motor: '+(selectorNames[weightedSelection.model]??weightedSelection.model):' · Esperando selección'}</span><strong className={directionClass(side(weightedSelection?.score))}>{side(weightedSelection?.score)==='SUBE'?'↑ SUBE':side(weightedSelection?.score)==='BAJA'?'↓ BAJA':'EN ESPERA'}</strong><small>70% historial horario · 20% últimos 20 · 10% últimos 4</small><small>{weightedSelection?.evidence.mode==='weighted_hour'?'Selección por hora · muestra ajustada':weightedSelection?.evidence.mode==='weighted_global'?'Muestra horaria corta · usa historial global':weightedSelection?.evidence.mode==='fallback_v6'?'Muestra insuficiente · respaldo V6':'Señal fija por 15 min · solo análisis'}</small><small>{weightedStats?.n?'Aciertos propios: '+weightedStats.hits+'/'+weightedStats.n+' · '+pct(weightedStats.hits/weightedStats.n):'Aún sin cierres propios'}</small>{weightedPair&&weightedPair.n>0&&<small>Comparación emparejada: {weightedPair.weighted_hits}/{weightedPair.n} nuevo · {weightedPair.original_hits}/{weightedPair.n} original</small>}</div>
        <div className="pro-fixed-section"><h2>BTC · SELECTOR HORARIO EXPERIMENTAL 15M</h2><span>{time(start)} – {time(end)}{hourSelection?' · Motor: '+(selectorNames[hourSelection.model]??hourSelection.model):' · Esperando selección'}</span><strong className={directionClass(side(hourSelection?.score))}>{side(hourSelection?.score)==='SUBE'?'↑ SUBE':side(hourSelection?.score)==='BAJA'?'↓ BAJA':'EN ESPERA'}</strong><small>Resultado fijo hasta el cierre · Coinbase · Prueba</small></div>
        <div className="pro-fixed-section historical-signal">
          <h2>Histórico 100 % por hora</h2>
          <span>{time(start)} – {time(end)} · {historical?'Motor: '+historicModel:now<due+(delay?45:60)?'Esperando selección':'Sin señal registrada'}</span>
          <strong className={directionClass(side(historical?.score))}>{side(historical?.score)==='SUBE'?'↑ SUBE':side(historical?.score)==='BAJA'?'↓ BAJA':'EN ESPERA'}</strong>
          <small>Todos los días · Misma hora de Chicago · Señal fija</small>
          {historical&&<small>Motor en esta hora: {historical.evidence.hour_hits}/{historical.evidence.hour_n} aciertos al elegir</small>}
          {historical&&historical.evidence.rank>1&&<small>Puesto {historical.evidence.rank} · Líder sin señal disponible: {selectorNames[historical.evidence.leader]}</small>}
          <small>{historicStats?.n?'Aciertos propios: '+historicStats.hits+'/'+historicStats.n+' · '+pct(historicStats.hits/historicStats.n):'Aún sin cierres propios'}</small>
        </div>
        <div className="pro-fixed-section historical-signal">
          <h2>V7 adaptativo · 15 min</h2>
          <span>{time(start)} – {time(end)} · {v7?'Motor: '+v7Name:now<due+(delay?45:60)?'Esperando selección':'Sin señal registrada'}</span>
          <strong className={directionClass(side(v7?.score))}>{side(v7?.score)==='SUBE'?'↑ SUBE':side(v7?.score)==='BAJA'?'↓ BAJA':'EN ESPERA'}</strong>
          <small>Coinbase · Señal fija · Prueba independiente</small>
          {v7&&<small>Tendencia {v7.evidence.context.trend??'—'} · Volatilidad {v7.evidence.context.regime??'—'} · Emitida en {(v7.made-start).toFixed(1)} s</small>}
          <small>{v7Stats?.n?'Aciertos propios: '+v7Stats.hits+'/'+v7Stats.n+' · '+pct(v7Stats.hits/v7Stats.n):'Aún sin cierres propios'}</small>
        </div>
        </>}
        <HourlyPerformance now={now} data={hourly} fresh={ready}/>
        <p className="pro-market-note">El objetivo Kalshi es informativo; no influye en los motores. Kalshi liquida con el índice BRTI.</p>
      </section>
    <div className="pro-bottom">
      {research&&<small>V8 del Panel Pro · Referencia independiente de este experimento</small>}
      {!delay&&<MicrostructurePanel data={micro.data} now={now} error={micro.isError}/>}
      {research?<><Comparison groups={exp.data?.groups}/><Pairs data={exp.data}/></>:<Comparison v7={d?.v7} mismatch={d?.paired_audit?.mismatches} common={d?.historical_hour?.common}/>}
      <HistoryPanel key={research} research={research} delay={research?settings[research].seconds/60:delay}/>
      <MotorArchive key={'archive-'+research} research={research} delay={research?settings[research].seconds/60:delay} now={now} audit={research?undefined:d}/>
      <section className="pro-card"><div className="pro-card-head"><h2><CheckCircle2 size={17}/> Historial V5</h2><small>Últimos {hist.length} cierres</small></div>
      <div className="pro-history">{hist.map(x=><span key={x.start} className={x.actual===x.directions.v5?'hit':'miss'} title={time(x.start)+' · '+(x.actual===x.directions.v5?'Acierto':'Error')} aria-label={time(x.start)+' '+(x.actual===x.directions.v5?'Acierto':'Error')}>{x.actual===x.directions.v5?'✓':'×'}</span>)}</div>
      <div className="pro-history-stat"><div><small>Aciertos</small><b className="pro-up">{hits}</b></div><div><small>Errores</small><b className="pro-down">{hist.length-hits}</b></div><div><small>Precisión</small><b>{hist.length?pct(hits/hist.length):'—'}</b></div></div>
      </section>
      <section className="pro-card"><div className="pro-card-head"><h2><BarChart3 size={17}/> Flujo de órdenes</h2><small>60 s anteriores a apertura</small></div>{buy!==undefined?<><div className="pro-flow"><i style={{width:(100*buy)+'%'}}/><i style={{flex:1}}/></div><div className="pro-flow-label"><b className="pro-up">Compras {pct(buy)}</b><b className="pro-down">Ventas {pct(1-buy)}</b></div><p>{flow?.trades} operaciones · Volumen {flow?.volume.toFixed(4)} BTC · Fijo en el intervalo</p></>:<p>Sin cobertura real de operaciones para este intervalo.</p>}</section>
      <section className="pro-card"><div className="pro-card-head"><h2><Activity size={17}/> Contexto de mercado</h2></div><div className="pro-context"><span>Volatilidad</span><strong>{adaptive?.context.regime??'—'}</strong><span>Tendencia</span><strong>{adaptive?.context.trend??'—'}</strong><span>DeepLOB</span><strong>{d?.book_target?d.book_count+' / '+d.book_target:'—'}</strong></div></section>
    </div>
    </div>
    {children}
    <footer>Solo análisis · Las señales se fijan por intervalo. No se ejecutan órdenes. El panel original y Oro permanecen disponibles en la barra superior.</footer>
  </div></main>
}
