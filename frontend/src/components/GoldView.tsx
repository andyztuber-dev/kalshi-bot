import GoldPanel from './GoldPanel'
import {useState,useEffect} from 'react'
import {useQuery} from '@tanstack/react-query'
import './gold.css'

type Point=[number,number]
type Call={t:number,made:number,ref:number,hybrid:number,empirical:number,final:number|null}
export type Data={
  bars?:number[][],server_at:number,status:'ok'|'weekend'|'offline'|'starting'|'stale',
  quote?:{price:number,bid:number,ask:number,ts:number},ticks?:Point[],week:Point[],
  live?:Call,anchor?:{t:number},history?:Call[],
  stats?:{n:number,pending:number,missing:number,hybrid:number,empirical:number},
  model:{n:number,last_bar:string,check:{n:number,hits:number,up:number}}
}
const price=(x:number)=>x.toLocaleString('en-US',{style:'currency',currency:'USD',minimumFractionDigits:2,maximumFractionDigits:3})
const date=(t:number)=>new Date(t*1000).toLocaleString('es-US',{day:'numeric',month:'short',hour:'numeric',minute:'2-digit'})
const pct=(x:number,n=1)=>n?(100*x/n).toFixed(2).replace('.',',')+' %':'—'
function Side({up}:{up:boolean}){
  return <b className={up?'gup':'gdown'}>{up?'↑ SUBE':'↓ BAJA O IGUAL'}</b>
}
function Plot({points}:{points:Point[]}){
  const [i,pick]=useState<number|null>(null)
  if(points.length<2)return <p>Esperando la serie de precios…</p>
  const ys=points.map(x=>x[1]),lo=Math.min(...ys),hi=Math.max(...ys)
  const last=points.length-1,focus=Math.min(last,i??last)
  const x=(j:number)=>j*700/last
  const y=(j:number)=>hi===lo?90:164-148*(ys[j]-lo)/(hi-lo)
  const line=points.map((_,j)=>x(j)+','+y(j)).join(' ')
  return <>
    <div className="growAu"><span>{date(points[focus][0])}</span><strong>{price(ys[focus])}</strong></div>
    <svg viewBox="0 0 700 180" width="100%" role="img" aria-label="Precio del oro en dólares por onza"
      onPointerLeave={()=>pick(null)} onPointerMove={e=>{const r=e.currentTarget.getBoundingClientRect();pick(Math.max(0,Math.round((e.clientX-r.left)*last/r.width)))}}>
      <defs><linearGradient id="aufill" x2="0" y2="1"><stop stopColor="#f6c567" stopOpacity=".28"/><stop offset="1" stopColor="#f6c567" stopOpacity="0"/></linearGradient></defs>
      {[16,90,164].map(v=><path key={v} d={'M0 '+v+'h700'} stroke="#334153" strokeDasharray="5 5"/>)}
      <polygon points={'0,180 '+line+' 700,180'} fill="url(#aufill)"/>
      <polyline points={line} fill="none" stroke="#f6c567" strokeWidth="2.6" strokeLinejoin="round"/>
      <path d={'M'+x(focus)+' 0v180'} stroke="#e1cd9e" strokeDasharray="4 5"/>
      <circle cx={x(focus)} cy={y(focus)} r="5" fill="#ffdf99"/>
    </svg>
    <div className="growAu"><small>{date(points[0][0])}</small><small>{date(points[last][0])}</small></div>
    <p>Mínimo {price(lo)} · Máximo {price(hi)}</p>
  </>
}
async function load():Promise<Data>{
  const r=await fetch('/api/gold/status',{cache:'no-store',signal:AbortSignal.timeout(10000)})
  if(!r.ok)throw Error()
  return r.json()
}
export default function GoldView(){
  const {data:d,isError,dataUpdatedAt}=useQuery({queryKey:['gold-spot'],queryFn:load,refetchInterval:5000,retry:1})
  const [tick,set]=useState(Date.now())
  useEffect(()=>{const timer=setInterval(()=>set(Date.now()),1000);return ()=>clearInterval(timer)},[])
  if(!d)return <main className="gold15">{isError?'Reconectando con la fuente de oro…':'Cargando oro…'}</main>
  const now=d.server_at+Math.max(0,tick-dataUpdatedAt)/1000
  const q=d.quote,st=d.stats,check=d.model.check
  const fresh=!isError&&d.status==='ok'&&q&&now-q.ts<=30
  const call=fresh&&d.live&&d.live.t<=now&&now<d.live.t+900?d.live:null
  const status=isError||d.status==='offline'?'Reconectando':d.status==='weekend'?'Pausa de fin de semana':
    d.status==='starting'?'Conectando':fresh?'En seguimiento':'Cotización atrasada'
  const next=Math.floor(now/900)*900+900
  const seconds=Math.ceil(next-now)
  const remaining=String(Math.floor(seconds/60)).padStart(2,'0')+':'+String(seconds%60).padStart(2,'0')
  const pending=!fresh?'Se necesitan cotizaciones recientes en dos inicios consecutivos de 15 minutos.':
    d.anchor?.t===next-900?'Referencia guardada. Próximo cálculo a las '+date(next):
    now%900<60?'Esperando precio de apertura…':'Próxima referencia · '+date(next)
  const recent=(d.ticks?.length??0)>1&&fresh
  return <main className="pro-shell"><GoldPanel d={d} now={now} status={status} fresh={!!fresh} remaining={remaining}/><details className="gold15"><summary style={{cursor:"pointer",padding:18}}>Vista clásica · Gráficas, historial y prueba histórica</summary><div className="auwrap">
    <div className="growAu"><h1>Oro · XAU/USD</h1><strong>{status}</strong></div>
    <small>15 minutos · Dólares por onza troy · Solo simulación · Hora local</small>
    <div className="augrid">
      <article><h2>{fresh?'Precio al contado':'Última cotización'} · Swissquote</h2>
        <div className="aubig">{q?price(q.price):'—'}</div>
        {q&&<><p>Precio medio · {date(q.ts)}</p><p>Bid {price(q.bid)} · Ask {price(q.ask)}</p></>}
      </article>
      <article><h2>Predicción fija · Híbrido</h2>
        {call?<><div className="aubig"><Side up={call.hybrid>=.5}/></div>
          <p>{date(call.t)} – {date(call.t+900)}</p><p>Referencia {price(call.ref)} · Quedan {remaining}</p>
          <p>Sube {pct(call.hybrid)} · Baja o igual {pct(1-call.hybrid)}</p>
          <p>Patrones similares · <Side up={call.empirical>=.5}/></p>
          <small>Puntuaciones experimentales sin calibrar.</small></>:
          <><h3>Sin señal vigente</h3><p>{pending}</p></>}
      </article>
    </div>
    <article><h2>{recent?'Swissquote · Muestras por minuto':'BullionVault · Última semana por hora'}</h2>
      <Plot points={recent?d.ticks!:d.week}/>
      <small>{recent?'Primer precio recibido por minuto. Se omiten los huecos.':'Gráfica de referencia independiente. Las señales en vivo se calculan y evalúan con precios de Swissquote.'}</small>
    </article>
    <article><h2>Aciertos en vivo</h2>
      {st&&st.n>0?<>{(['hybrid','empirical'] as const).map(k=><div className="growAu" key={k}><span>{k==='hybrid'?'Híbrido':'Patrones similares'}</span><b>{st[k]} / {st.n} · {pct(st[k],st.n)}</b></div>)}</>:<p>Aún no hay cierres verificados.</p>}
      {st&&<small>{st.pending} pendientes · {st.missing} sin cierre</small>}
      {d.history?.filter(h=>h.t+900<=now).map(h=><div key={h.t} className="growAu"><small>{date(h.t)}</small><Side up={h.hybrid>=.5}/><span>{h.final==null?'Sin cierre':(h.final>h.ref)===(h.hybrid>=.5)?'Acierto':'Fallo'}</span></div>)}
    </article>
    <article><h2>Prueba histórica · XAU/USD</h2>
      <p>Híbrido {pct(check.hits,check.n)} · Siempre sube {pct(check.up,check.n)} · {check.n.toLocaleString('es')} intervalos de prueba.</p>
      <p>Modelo experimental entrenado con barras de 2022 a julio de 2025. Combina regresión logística y frecuencia de subidas tras movimientos similares. La muestra histórica no demuestra una ventaja.</p>
      <small>Se fija el primer precio medio fresco de cada cuarto de hora durante su primer minuto. Si falta una referencia, se omite ese resultado.</small>
    </article>
  </div></details></main>
}
