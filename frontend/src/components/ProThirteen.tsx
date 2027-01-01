import {useEffect,useState} from 'react'
import {useQuery} from '@tanstack/react-query'
import './v13.css'
type Feed={status:string;received?:number;end:number;start?:number;low?:number;high?:number;signal?:number|null;at?:number;chance?:number;error?:string;early?:boolean}
type Chart={t:number;ref?:number;updated:number;chart:number[][];market:{price?:number;rate?:number;oi?:number;heat:number[];cvd:number;book:number;liq:number;big:number;live:Record<string,{ok:boolean}>}}

type Mark={source?:string;terry?:Feed;range?:Feed;selected?:string[];t:number;ref?:number;signal:number|null;p?:number;status:string;reason?:string;
  y:number|null;final?:number;price?:number;ms:number;votes?:Record<string,number>;
  factors?:Record<string,number|null>;deep?:Record<string,number[]>;leader?:string;cvd?:number;oi?:number;big?:number;liq?:number}
type State={research?:{t:number;updated:number;n:number;up:number;down:number;prob?:number;band?:number[];ref?:number};block?:{updated:number;height:number;ts:number;hash:string;count:number;large:number;largest:number};trial?:{early:boolean;seen:number;checks:number;brier:number[]}[];marketView?:Chart;external?:{range?:Feed;terry?:Feed};source?:string|null;proCount?:number|null;server:number;updated:number;n:number|null;venues:number;observed:number;history:Mark[];
  hits:number;total:number;trades:number;pnl:number;pairs:Record<string,number[]>;hours:Record<string,number[]>}
const pct=(v?:number)=>v==null?'—':(100*v).toFixed(1)+'%'
const usd=(v?:number)=>v==null?'—':v.toLocaleString('en-US',{style:'currency',currency:'USD'})
const time=(t:number)=>new Date(t*1000).toLocaleString('es-ES',{timeZone:'America/Chicago',day:'2-digit',month:'2-digit',hour:'2-digit',minute:'2-digit'})
const mm=(s:number)=>[Math.floor(s/60),Math.floor(s%60)].map(x=>String(x).padStart(2,'0')).join(':')
const direction=(r:Mark)=>r.signal==null?r.status:r.signal?'SUBE':'BAJA'
const names:Record<string,string>={lead:'Adelanto entre bolsas',absorb:'Absorción',cascade:'Liquidaciones en cadena',regime:'Régimen',ofi:'OFI',depth:'Profundidad',fleeting:'Órdenes fugaces',refill:'Reposición',oi:'Cambio de interés abierto',kalman:'Kalman',markov:'Markov bayesiano',entropy:'Entropía'}
const flex={display:'flex',flexWrap:'wrap' as const,gap:14,alignItems:'center'}
function useTrade(){
  const [price,setPrice]=useState<{ts:number;value:number}|null>(null)
  useEffect(()=>{
    let ws:WebSocket|undefined, retry=0, expire=0, guard=0, stopped=false, id=0
    const start=()=>{
      if(stopped)return
      const socket=ws=new WebSocket('wss://ws-feed.exchange.coinbase.com')
      const arm=()=>{clearTimeout(guard);guard=window.setTimeout(()=>socket.close(),7000)}
      arm()
      socket.onopen=()=>socket.send(JSON.stringify({type:'subscribe',product_ids:['BTC-USD'],channels:['matches','heartbeat']}))
      socket.onmessage=e=>{
        if(stopped||socket!==ws)return
        let m
        try{m=JSON.parse(e.data)}catch{return}
        if(m.product_id!=='BTC-USD')return
        if(m.type==='heartbeat'){arm();return}
        if(m.type!=='match'||!(m.trade_id>id)||!(Number(m.price)>0)||!(Math.abs(Date.now()-Date.parse(m.time))<5000))return
        id=m.trade_id
        setPrice({ts:Date.parse(m.time)/1000,value:Number(m.price)})
        clearTimeout(expire)
        expire=window.setTimeout(()=>setPrice(null),5000)
      }
      socket.onclose=()=>{if(!stopped){setPrice(null);retry=window.setTimeout(start,3000)}}
    }
    start()
    return ()=>{stopped=true;clearTimeout(retry);clearTimeout(expire);clearTimeout(guard);ws?.close()}
  },[])
  return price
}
function Details({r}:{r:Mark}){
  return <div style={{display:'grid',gap:8,padding:'10px 0'}}>
    <span>Modelo · {r.source??'—'}</span>
    {r.terry&&<span>TerryCalls · {r.terry.signal?'SUBE':'BAJA'} {pct(r.terry.chance)} · {r.terry.early?'antes del corte':'posterior al corte'} · recibido {time(r.terry.received!)}</span>}
    {r.range&&<span>BTC Forecaster · {usd(r.range.low)} – {usd(r.range.high)} · {r.range.early?'antes del corte':'posterior al corte'}</span>}
    <span>Apertura {usd(r.ref)} · Lectura {usd(r.price)} · Cierre {usd(r.final)} · Registro +{r.ms} ms</span>
    <span>{r.reason||r.status} · P(sube) {pct(r.p)}</span>
    {r.votes&&<><div style={flex}>{Object.entries(r.votes).map(([k,p])=><span key={k}>{k.toUpperCase()} {pct(p)}</span>)}</div>
      <small>Puntuaciones de apertura ajustadas al corte. CVD {r.cvd?.toFixed(3)} BTC · Grandes operaciones netas {r.big?.toFixed(3)} BTC · Liquidaciones netas {r.liq?.toFixed(3)} BTC · Interés abierto {r.oi??'—'}</small>
      <div style={flex}>{Object.entries(r.factors??{}).map(([k,v])=><span key={k}>{names[k]} {v?.toFixed(3)??'—'}</span>)}</div>
      {r.selected&&<small>Factores adicionales seleccionados · {r.selected.map(k=>names[k]).join(', ')||'ninguno'}</small>}
      <small>Líder {r.leader??'—'} · Libro profundo {Object.entries(r.deep??{}).map(([k,v])=>k+' '+v[0]+' niveles').join(', ')||'sin cobertura'}. Las órdenes fugaces y reposiciones son indicios, no prueban manipulación ni órdenes ocultas.</small></>}
  </div>
}
export default function ProThirteen(){
  const [tick,setTick]=useState(Date.now)
  useEffect(()=>{const timer=setInterval(()=>setTick(Date.now()),250);return ()=>clearInterval(timer)},[])
  const q=useQuery({queryKey:['pro-v13'],queryFn:async():Promise<State>=>{
    const r=await fetch('/api/pro-v13/status',{cache:'no-store',signal:AbortSignal.timeout(5000)})
    if(!r.ok)throw Error()
    const s=await r.json()
    if(s.offline||!s.history)throw Error()
    return s
  },refetchInterval:()=>{const age=Date.now()/1000%900;return age>=179&&age<182?250:1000},retry:1})
  const s=q.data,now=s?s.server+Math.max(0,tick-q.dataUpdatedAt)/1000:tick/1000
  const t=Math.floor(now/900)*900,wait=t+180-now
  const ok=s&&!q.isError&&now-s.updated<12
  const current=ok?s.history.find(r=>r.t===t):undefined
  const label=!ok?'CONECTANDO':current?direction(current):wait>0?'EN ESPERA':wait> -2?'EVALUANDO':'SIN CAPTURA'
  const quote=useTrade()
  const view=s?.marketView
  const chart=view?.t===t&&now-view.updated<6?view:undefined
  const direct=quote&&quote.ts>=t&&quote.ts<t+900&&now-quote.ts<5&&quote.ts<=now+2?quote:null
  const market=chart?.market,price=direct?.value??market?.price,ref=current?.ref??chart?.ref
  const diff=price&&ref?price-ref:null
  const ext=ok?s.external:undefined
  const valid=(f?:Feed)=>f?.status==='ok'&&f.end===t+900?f:undefined
  const range=valid(ext?.range),terry=valid(ext?.terry)
  const research=s?.research?.t===t&&now-s.research.updated<7?s.research:null
  const block=s?.block&&now-s.block.updated<135?s.block:null
  const full=(x?:number)=>x==null?'—':time(x)+':'+String(Math.floor(x)%60).padStart(2,'0')
  const forecast=ext?.range
  const points=(chart?.chart??[]).filter(([ts])=>ts>=t&&ts<t+900&&(!direct||ts<Math.floor(direct.ts)))
  if(direct)points.push([direct.ts,direct.value])
  const gaps=points.map(([ts],i)=>[points[i-1]?.[0]??t,ts]).filter(([a,b])=>b-a>5)
  const [cursor,setCursor]=useState<number|null>(null)
  const pick=cursor==null?undefined:points.find(([ts])=>Math.abs(ts-cursor)<2)
  const levels:[string,number|undefined,string][]=[['Máx.',range?.high,'#55ecaa'],['Apertura',ref,'#ffdb84'],['Mín.',range?.low,'#ff907f']]
  const values=[...points.map(a=>a[1]),...levels.map(a=>a[1]??0)].filter(v=>v>0)
  const lo=Math.min(...values),hi=Math.max(...values)
  const y=(p:number)=>hi===lo?90:160-140*(p-lo)/Math.max(hi-lo,.01)
  const votes=Object.values(current?.votes??{})
  const confidence=current?.signal==null||current.p==null?undefined:current.signal?current.p:1-current.p
  const hist=s?.history??[]
  const unavailable=(f?:Feed)=>!f?'Esperando datos':f.status==='key'?'Requiere clave':f.end<=now?'Vencida':f.error||'Otra ventana'
  const info=(f?:Feed)=>f?<p>Última lectura {f.received?time(f.received):'—'} · {f.error?'Reintento · '+f.error:'Chicago'}</p>:null
  return <main className="v13"><div>
    <header><h1>Ⅴ　PRO V13</h1><small>GLOBAL INTELLIGENCE</small></header>
    <div className="pair"><b>₿　BTC / USD · 15 min</b><small>Chicago · {ok?'En línea':'Conectando'}</small></div>
    <section className={'hero '+(current?.signal==null?'':current.signal?'up':'down')}>
      <div><small>PREDICCIÓN FIJA · MINUTO 3</small>
        <h2>{current?.signal==null?'':current.signal?'↗ ':'↘ '}{label}</h2>
        <b>{confidence!=null?current?.status+' · '+pct(confidence):wait>0?'Corte en '+mm(Math.ceil(wait)):current?.reason}</b>
        {confidence!=null&&<progress value={confidence} max={1}/>}
        <p>Corte {time(t+180).slice(-5)} · Cierre {time(t+900).slice(-5)}</p>
      </div>
      <div className="ring" style={{background:'conic-gradient(#f6d48a '+(t+900-now)/9+'%,#2e4056 0)'}}><div>{mm(Math.ceil(t+900-now))}<small>al cierre</small></div></div>
    </section>
    <section>
      <div className="pair"><div><small>Coinbase · {direct?'Directo':price?'Servidor':'Esperando precio'}</small><h3>{usd(price)}</h3></div>
        <b className={diff==null?'':diff>=0?'up':'down'}>{diff!=null&&ref?(diff>=0?'+':'')+usd(diff)+' ('+(100*diff/ref).toFixed(2)+'%'+')':'—'}</b></div>
      <svg viewBox="0 0 670 180" style={{touchAction:'pan-y'}} onPointerLeave={()=>setCursor(null)} onPointerMove={e=>{const box=e.currentTarget.getBoundingClientRect();setCursor(t+(e.clientX-box.left)*670/box.width*900/560)}} onPointerDown={e=>{const box=e.currentTarget.getBoundingClientRect();setCursor(t+(e.clientX-box.left)*670/box.width*900/560)}} role="img" aria-label="BTC/USD y límites vigentes de BTC Forecaster">
        {range?.high&&range.low&&<rect width="560" y={y(range.high)} height={y(range.low)-y(range.high)} fill="#163951" opacity=".55"/>}
        {[0,180,450,720,900].map(d=><line key={d} x1={560*d/900} x2={560*d/900} y2="180" stroke="#314963"/>)}
        {values.length>0&&[hi,(lo+hi)/2,lo].slice(0,hi===lo?1:3).map(p=><text key={p} x="668" textAnchor="end" y={y(p)+5} fontSize="17" fill="#c2d9ed">{usd(p)}</text>)}
        {gaps.map(([a,b])=><rect key={a} x={560*(a-t)/900} y="0" height="180" width={560*(b-a)/900} fill="#a1adc6" opacity=".18"/>)}
        {levels.map(([k,p,c])=>p?<line key={k} x2="560" y1={y(p)} y2={y(p)} stroke={c} strokeDasharray="7 4" strokeWidth="2"/>:null)}
        <path d={points.map(([ts,p],i)=>(!i||ts-points[i-1][0]>5?'M':'L')+((ts-t)*560/900)+' '+y(p)).join(' ')} fill="none" stroke="#45ccff" strokeWidth="2.5"/>
        {points.slice(-1).map(([ts,p])=><circle key="last" cx={(ts-t)*560/900} cy={y(p)} r="4" fill="#45ccff"/>)}
        {pick&&<circle cx={(pick[0]-t)*560/900} cy={y(pick[1])} r="6" stroke="white" fill="#0b91c8"/>}
      </svg>
      <div style={{position:'relative',width:'83.58%',height:24}}>{[0,180,450,900].map(d=><small key={d} style={{position:'absolute',fontSize:11,left:(d/9)+'%',transform:d?'translateX(-50%)':'none',whiteSpace:'nowrap'}}>{time(t+d).slice(-5)+(d===450?':30':'')}</small>)}</div>
      <small>{pick?full(pick[0])+' · '+usd(pick[1]):'Toca la curva para ver hora y precio'}{gaps.length?' · Gris = sin lecturas':''}</small>
      <div className="pair">{levels.map(([k,p,c])=><small key={k} style={{color:c}}>{k} {usd(p)}</small>)}</div>
      <div className="forecast13"><b>BTC Forecaster · 90 %</b>　{range?'Vence en '+mm(Math.ceil(range.end-now)):unavailable(forecast)}
        <p>Chicago · {full(forecast?.start)} → {full(forecast?.end)}</p>
        <small>Última lectura válida {full(forecast?.received)} {forecast?.error?' · '+forecast.error:''}</small>
        {range&&price!=null&&<p>{price>range.high!?'Por encima del rango':price<range.low!?'Por debajo del rango':'Dentro del rango'} · Amplitud {usd(range.high!-range.low!)}</p>}
      </div>
      <details><summary>Bolsas {ok?s.venues:'—'}/6　 Motores {votes.length||'—'}/9　 A favor {votes.length&&current?.signal!=null?votes.filter(p=>Number(p>=.5)===current.signal).length+'/'+votes.length:'—'}</summary>
        {market&&<p>{Object.entries(market.live).map(([k,v])=>k+(v.ok?' ✓':' —')).join(' · ')}</p>}
        {current?<Details r={current}/>:<p>Los votos se fijan al minuto 3.</p>}
      </details>
      {market&&<details><summary>Flujo, liquidez y derivados</summary><p>CVD {market.cvd?.toFixed(3)} BTC · Libro {market.book?.toFixed(3)} · Grandes operaciones {market.big?.toFixed(3)} BTC · Liquidaciones {market.liq?.toFixed(3)} BTC</p>
        <p>Bybit · Interés abierto {market.oi??'—'} · Financiación {market.rate==null?'—':(100*market.rate).toFixed(5)+'%'}</p>
        <p>Liquidez por zona · {market.heat.join(' / ')}</p></details>}
    </section>
    <section><h4>Análisis experimental · Sin voto</h4>
      <details open><summary>Hawkes · {research?'↑ '+research.up.toFixed(3)+' / ↓ '+research.down.toFixed(3)+' eventos/s':'Esperando 60 s continuos'}</summary>
        <p>Intensidades de movimientos de precio por segundo en Coinbase. Últimos {research?.n??0} s · decaimiento 8 s · excitación 0,45. Parámetros fijos, sin calibrar.</p></details>
      <details open><summary>Monte Carlo · {research?.band?'P(cierre sobre apertura) '+pct(research.prob):'Esperando datos'}</summary>
        {research?.band&&<b>{usd(research.band[0])} – {usd(research.band[1])}</b>}
        <p>Intervalo central del 90 % · 10 000 simulaciones hasta {time(t+900).slice(-5)}. Volatilidad reciente y rendimiento logarítmico medio supuesto de cero. Actualización {full(research?.updated)}.</p></details>
      <details open><summary>Bitcoin · {block?'Bloque '+block.height:'Sin bloque reciente verificado'}</summary>
        {block&&<><b>{block.large} de {block.count} con salidas ≥ 100 BTC · Mayor {block.largest.toFixed(3)} BTC</b>
        <p>Bloque {full(block.ts)} · Consulta {full(block.updated)} · Chicago</p>
        <a style={{color:'#6bdcff'}} href={'https://mempool.space/block/'+block.hash} target="_blank" rel="noreferrer">Ver bloque ↗</a></>}
        <p>Muestra de hasta 24 transacciones confirmadas por bloque observado, excluida la recompensa. Incluye cambio y no identifica propietarios ni dirección de mercado.</p></details>
    </section>
    <section><h4>Inteligencia externa</h4><small>Solo referencia · Sin voto en V13</small>
      <details><summary>BTC Forecaster　{range?usd(range.low)+' – '+usd(range.high):unavailable(ext?.range)} {range?.error?'· Última válida':''}</summary>
        <p>Rango estimado del 90 % · Solo se dibuja si coincide con la ventana actual. No indica dirección.</p>{info(ext?.range)}</details>
      <details><summary>TerryCalls　{!terry?unavailable(ext?.terry):terry.signal==null?'Sin señal':(terry.signal?'↗ SUBE ':'↘ BAJA ')+pct(terry.chance)} {terry?.error?'· Última válida':''}</summary>
        <p>Polymarket · Confianza al emitir la señal {terry?.at?time(terry.at):'—'}. Puede usar otra referencia de cierre.</p>{info(ext?.terry)}</details>
      <details><summary>Comparar con V13 · últimos 96 cortes</summary>
        {[true,false].map(early=>{
          const rows=hist.filter(r=>r.terry?.early===early&&r.signal!=null&&r.y!=null)
          const bands=hist.filter(r=>r.range?.early===early&&r.final!=null)
          return <p key={String(early)}>{early?'Recibidas antes del minuto 3':'Recibidas desde el minuto 3'} · Aciertos frente a Coinbase · TerryCalls {rows.filter(r=>r.terry?.signal===r.y).length}/{rows.length} · V13 {rows.filter(r=>r.signal===r.y).length}/{rows.length} · Dentro del rango {bands.filter(r=>r.final!>=r.range!.low!&&r.final!<=r.range!.high!).length}/{bands.length}</p>
        })}
        <h4>Prueba de combinación · sin voto</h4>
        {s?.trial?.map(a=><p key={String(a.early)}>{a.early?'Antes del corte':'Seguimiento posterior'} · {a.checks?'Brier V13 '+a.brier[0].toFixed(3)+' · combinado '+a.brier[1].toFixed(3)+' · '+a.checks+' casos':'Aprendizaje '+a.seen+'/20 · evaluación desde el caso 21'}</p>)}
        <small>Simulación cronológica sobre los últimos 96 cortes con probabilidades disponibles. Menor Brier indica menor error. El seguimiento posterior dispone de más tiempo de observación.</small><br/>
        <small>Primera lectura válida por fuente desde la activación. 0/0 significa sin muestra.</small>
      </details>
    </section>
    {s&&<section><h4>Historial V13</h4><small>{s.hits}/{s.total} aciertos acumulados · Hora del corte</small>
      {hist.slice(0,3).map(r=><details key={r.t}><summary>{time(r.t+180)}　{direction(r)}　{r.signal==null?'':r.status+' · '+(r.y==null?'Pendiente':r.signal===r.y?'Acierto':'Fallo')}</summary><Details r={r}/></details>)}
      <details><summary>Ver últimos {hist.length} cortes</summary>{hist.map(r=><details key={r.t}><summary>{time(r.t+180)} · {direction(r)} · {r.signal==null?'Sin voto':r.y==null?'Pendiente':r.signal===r.y?'Acierto':'Fallo'}</summary><Details r={r}/></details>)}</details>
      <details><summary>Aprendizaje · {s.source??'Preparando'} · {s.n??'—'}/120 propios</summary><p>Observación {mm(s.observed)} · PRO 3 {s.proCount??'—'} compatibles. Media desde 65 %, fuerte desde 80 %, excepcional desde 90 %. Puede abstenerse.</p></details>
      <details><summary>Comparación · PRO 3 y V12 · resultados por hora</summary>
        {Object.entries(s.pairs).map(([k,[n,a,b]])=><p key={k}>{k==='pro'?'PRO 3 · 70/20/10':'V12 · 02:49'} · {n} cierres comunes · V13 {a} aciertos · referencia {b}</p>)}
        <div style={flex}>{Object.entries(s.hours).map(([h,[a,n]])=><span key={h}>{h} h · {a}/{n} · {pct(a/n)}</span>)}</div>
        <p>Simulación BTC · {s.trades} entradas · {s.trades?usd(s.pnl):'—'} acumulados. Exposición de 100 USD por señal, larga o corta hasta el cierre, con una operación de mercado observada en los 5 s posteriores. Sin comisiones ni deslizamiento. No representa resultados de Kalshi.</p>
      </details>
    </section>}<footer>Análisis experimental · Sin órdenes</footer></div></main>
}
