import {useEffect,useState} from 'react'
import {useQuery} from '@tanstack/react-query'
import {Activity,Clock3} from 'lucide-react'
import ProView from './ProView'

type Mark={selected?:string[];t:number;ref?:number;signal:number|null;p?:number;status:string;reason?:string;
  y:number|null;final?:number;price?:number;ms:number;votes?:Record<string,number>;
  factors?:Record<string,number|null>;deep?:Record<string,number[]>;leader?:string;cvd?:number;oi?:number;big?:number;liq?:number}
type State={source?:string|null;proCount?:number|null;server:number;updated:number;n:number|null;venues:number;observed:number;history:Mark[];
  hits:number;total:number;trades:number;pnl:number;pairs:Record<string,number[]>;hours:Record<string,number[]>}
const pct=(v?:number)=>v==null?'—':(100*v).toFixed(1)+'%'
const usd=(v?:number)=>v==null?'—':v.toLocaleString('en-US',{style:'currency',currency:'USD'})
const time=(t:number)=>new Date(t*1000).toLocaleString('es-ES',{timeZone:'America/Chicago',day:'2-digit',month:'2-digit',hour:'2-digit',minute:'2-digit'})
const mm=(s:number)=>[Math.floor(s/60),Math.floor(s%60)].map(x=>String(x).padStart(2,'0')).join(':')
const direction=(r:Mark)=>r.signal==null?r.status:r.signal?'SUBE':'BAJA'
const names:Record<string,string>={lead:'Adelanto entre bolsas',absorb:'Absorción',cascade:'Liquidaciones en cadena',regime:'Régimen',ofi:'OFI',depth:'Profundidad',fleeting:'Órdenes fugaces',refill:'Reposición',oi:'Cambio de interés abierto',kalman:'Kalman',markov:'Markov bayesiano',entropy:'Entropía'}
const flex={display:'flex',flexWrap:'wrap' as const,gap:14,alignItems:'center'}
function Live(){
  const [price,setPrice]=useState<number|null>(null)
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
        setPrice(Number(m.price))
        clearTimeout(expire)
        expire=window.setTimeout(()=>setPrice(null),5000)
      }
      socket.onclose=()=>{if(!stopped){setPrice(null);retry=window.setTimeout(start,3000)}}
    }
    start()
    return ()=>{stopped=true;clearTimeout(retry);clearTimeout(expire);clearTimeout(guard);ws?.close()}
  },[])
  return <b>Coinbase directo · {usd(price??undefined)}</b>
}
function Details({r}:{r:Mark}){
  return <div style={{display:'grid',gap:8,padding:'10px 0'}}>
    <span>Apertura {usd(r.ref)} · Lectura {usd(r.price)} · Cierre {usd(r.final)} · Registro +{r.ms} ms</span>
    <span>{r.reason||r.status} · P(sube) {pct(r.p)}</span>
    {r.votes&&<><div style={flex}>{Object.entries(r.votes).map(([k,p])=><span key={k}>{k.toUpperCase()} {pct(p)}</span>)}</div>
      <small>Puntuaciones de apertura ajustadas al corte. CVD {r.cvd?.toFixed(3)} BTC · Grandes operaciones netas {r.big?.toFixed(3)} BTC · Liquidaciones netas {r.liq?.toFixed(3)} BTC · Interés abierto {r.oi??'—'}</small>
      <div style={flex}>{Object.entries(r.factors??{}).map(([k,v])=><span key={k}>{names[k]} {v?.toFixed(3)??'—'}</span>)}</div>
      {r.selected&&<small>Factores adicionales seleccionados · {r.selected.map(k=>names[k]).join(', ')||'ninguno'}</small>}
      <small>Líder {r.leader??'—'} · Libro profundo {Object.entries(r.deep??{}).map(([k,v])=>k+' '+v[0]+' niveles').join(', ')||'sin cobertura'}. Las órdenes fugaces y reposiciones son indicios, no prueban manipulación ni órdenes ocultas.</small></>}
  </div>
}
function Signal(){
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
  return <>
    <div className="pro-heading"><div><span className="pro-eyebrow"><Activity size={14}/> BTC/USD · GLOBAL INTELLIGENCE</span><h1>PRO V13 · 3 minutos</h1></div><span className={'pro-status '+(ok?'ready':'')}><i/>{ok?'Datos actualizados':'Conectando'}</span></div>
    <section className="pro-card" style={{display:'grid',gap:10}}>
      <div style={flex}><Live/><span>Chicago · Inicio {time(t)}</span><b style={{color:'#74e8ea'}}>Corte {time(t+180)}</b><span>Cierre {time(t+900)}</span></div>
      <span>Bolsas {ok?s.venues:'—'}/6 · Observación {ok?mm(s.observed):'—'} / 15:00 · V13 {ok?s.n??'—':'—'}/120 cierres propios</span>
      <span>{ok && s.source==='V13'?'Modelo propio V13':('PRO 3 · '+(ok?s.proCount??'—':'—')+' cierres compatibles · '+(ok && s.source==='PRO 3'?'Modelo inicial activo':'Pendiente de validación'))}</span>
      <small>Predicción fija al minuto 3 para el cierre frente a la apertura. Media desde 65%, fuerte desde 80%, excepcional desde 90%. Se puede abstener por calidad o desacuerdo.</small>
    </section>
    <section className="pro-hero pro-card" aria-label="Señal V13">
      <div className="pro-period"><small>V13 · 15 MIN</small><b>{time(t)} – {time(t+900)}</b><span>{wait>0?'Corte en '+mm(Math.ceil(wait)):'Corte +03:00'}</span></div>
      <div className="pro-main-signal"><span style={{fontSize:'clamp(18px,3vw,36px)',overflowWrap:'anywhere'}} className={current?.signal==null?'':current.signal?'pro-up':'pro-down'}>{label}</span><small>{current?.reason??(current?.signal!=null?current.status:'Sin señal emitida')}</small></div>
      <div className="pro-estimates"><div><small>SUBE</small><strong className="pro-up">{pct(current?.p)}</strong></div><div><small>BAJA O IGUAL</small><strong className="pro-down">{current?.p==null?'—':pct(1-current.p)}</strong></div></div>
      <div className="pro-clock"><small><Clock3 size={14}/> CIERRE</small><strong>{mm(Math.ceil(t+900-now))}</strong></div>
    </section>
    {s&&<section className="pro-card" style={{display:'grid',gap:12}}>
      {current&&<details><summary>Detalle del corte · V13</summary><Details r={current}/></details>}
      <details><summary>Historial V13 · {s.hits}/{s.total} aciertos · últimos 96 cortes</summary>
        {s.history.map(r=><details style={{padding:8}} key={r.t}><summary>{time(r.t)} · {direction(r)} · {r.signal==null?'Sin voto':r.y==null?'Pendiente':r.y===r.signal?'Acierto':'Error'}</summary><Details r={r}/></details>)}
      </details>
      <details><summary>Comparación · PRO 3 y V12 · resultados por hora</summary>
        {Object.entries(s.pairs).map(([k,[n,a,b]])=><p key={k}>{k==='pro'?'PRO 3 · 70/20/10':'V12 · 02:49'} · {n} cierres comunes · V13 {a} aciertos · referencia {b}</p>)}
        <div style={flex}>{Object.entries(s.hours).map(([h,[a,n]])=><span key={h}>{h} h · {a}/{n} · {pct(a/n)}</span>)}</div>
        <p>Simulación BTC · {s.trades} entradas · {s.trades?usd(s.pnl):'—'} acumulados. Exposición de 100 USD por señal, larga o corta hasta el cierre, con una operación de mercado observada en los 5 s posteriores. Sin comisiones ni deslizamiento. No representa resultados de Kalshi.</p>
      </details>
    </section>}
    <h2>PRO original · referencia independiente</h2>
  </>
}
export default function ProThirteen({onDelay}:{onDelay:(m:number)=>void}){
  return <ProView timed initialDelay={3} onDelay={onDelay} intro={<Signal/>}/>
}
