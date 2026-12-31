import {useQuery} from '@tanstack/react-query'
import {labels} from './ProResearch'

type Estimate={ai:number|null;diffusion:number;entropy:number;ratio:number;sigma:number;n:number}
type Score={hits:number;n:number;base:number;brier:number|null}
type Science={metrics:{diffusion:Score;ai:Score};minimum:number;n:number;ready:boolean}
type Row={science?:Estimate;t:number;made:number;signal:number|null;actual:number|null;ref:number|null;final:number|null;reason?:string;ms:number;cvd?:number;large?:number;liquidations?:number;volume?:number;book?:number}
type Pair={n:number;hits:number;other:number}
type Panel={science?:Science;rows:Row[];pairs:Record<string,Pair>;hits:number;n:number;issued:number;total:number}
type Report={offline?:boolean;server:number;panels:Record<string,Panel>;samples:number;price:number|null;spread:number|null;oi:number|null;rate:number|null;venues:number;heatmap:number[][];live:Record<string,{provider?:string;issue?:string;bookAge?:number;ok:boolean;lag:number|null;age:number|null;dropped:number}>}
const clock=(t:number)=>new Date(t*1000).toLocaleTimeString('es-US',{timeZone:'America/Chicago',hour12:false})
const pct=(a:number,n:number)=>n?(100*a/n).toFixed(1)+'%':'—'
const side=(x?:number|null)=>x===1?'SUBE':x===0?'BAJA':'—'
const estimate=(v?:number|null)=>v==null?'—':side(Number(v>=.5))+' · P(sube) '+pct(v,1)
const box='rounded-xl border border-slate-700 bg-slate-900 p-4 overflow-x-auto'
export default function GlobalBTC({period}:{period:number}){
 const q=useQuery({queryKey:['global-btc'],queryFn:async():Promise<Report>=>{
  const r=await fetch('/api/global-btc/status',{cache:'no-store',signal:AbortSignal.timeout(5000)})
  if(!r.ok)throw Error()
  return r.json()
 },refetchInterval:q=>{const m=(q.state.data?.server??0)%period;return m<22||m>period-4?300:2500},retry:1})
 const d=q.data
 if(!d||d.offline||q.isError)return <div className="p-5">V9 Global · {q.isLoading?'Conectando…':'Sin datos recientes del colector'}</div>
 const p=d.panels[period],t=Math.floor(d.server/period)*period
 const r=p?.rows.find(x=>x.t===t)
 const sc=p?.science,a=r?.science
 const scale=Math.max(.001,...d.heatmap.flat())
 return <main className="overflow-auto text-slate-200 text-sm">
 <div className="mx-auto max-w-5xl p-3 space-y-3">
 <section className={box}>
 <div className="text-sky-300">BTC / USD · V9 Global · Experimental · Solo análisis</div>
 <h1 className="text-xl font-bold my-2">{period===900?'15 minutos · Apertura PRO':'17 min 48 s · Ciclo independiente'}</h1>
 <div>Chicago · {clock(t)} – {clock(t+period)} · Análisis previo de 17 min 48 s</div>
 <div className="my-3 text-2xl font-bold" style={{color:r?.signal===1?'#5eead4':r?.signal===0?'#fda4af':'#cbd5e1'}}>{r?.signal!=null?side(r.signal):r?.reason??(d.samples<1068?'Recopilando datos':'Esperando la próxima apertura')}</div>
 Coinbase USD {d.price??'—'} · {d.venues}/6 bolsas · {d.samples}/1068 muestras · Cálculo {r?.ms??'—'} ms {r?.signal!=null&&r.made!=null&&<span> · Señal fija a +{(r.made-t).toFixed(3)} s</span>}
 {r?.signal!=null&&<p className="mt-2">Volumen {r.volume} BTC · CVD {r.cvd} BTC · Flujo ≥ 100 mil USD o USDT {r.large} BTC · Desequilibrio {r.book} · Liquidaciones netas observadas {r.liquidations} BTC</p>}
 </section>
 <section className={box}>
 <h2 className="font-semibold text-lg text-sky-300">Ciencia e IA · Prueba independiente</h2>
 <p className="my-2">Difusión del precio · {estimate(a?.diffusion)}</p>
 <p>IA · Regresión logística · {estimate(a?.ai)}</p>
 {sc?<p className="my-2 text-slate-400">{sc.ready?'Modelo calibrado para la próxima apertura':sc.n<sc.minimum?'Recopilando cierres para entrenar':'Esperando ambas direcciones en entrenamiento y calibración'} · {sc.n} cierres · mínimo {sc.minimum}</p>:<p>Esperando datos del análisis</p>}
 {a&&<p>Volatilidad estimada {pct(a.sigma,1)} · Entropía {a.entropy.toFixed(3)} · Razón de varianzas 60 s / 10 s {a.ratio.toFixed(2)}</p>}
 <p className="my-2 text-slate-400">La difusión estima la probabilidad bajo un modelo estadístico. La IA se calibra con el último 25 % de sus ejemplos. Ambas se evalúan solo en cierres posteriores.</p>
 {sc&&<table className="w-full text-left"><thead><tr><th>Modelo</th><th>Comunes</th><th>Aciertos</th><th>V9 original global</th><th>Brier ↓</th></tr></thead>
 <tbody>{Object.entries(sc.metrics).map(([k,m])=><tr key={k}><td>{k==='ai'?'IA':'Difusión'}</td><td>{m.n}</td><td>{m.hits} · {pct(m.hits,m.n)}</td><td>{m.base} · {pct(m.base,m.n)}</td><td>{m.brier?.toFixed(4)??'—'}</td></tr>)}</tbody></table>}
 </section>
 <section className={box}>
 <h2 className="font-semibold text-lg">Últimos 30 días · {pct(p?.hits??0,p?.n??0)}</h2>
 {p&&<p>{p.hits} aciertos · {p.n-p.hits} fallos · {p.issued-p.n} sin cierre · {p.total-p.issued} omitidas</p>}
 <p className="my-2 text-slate-400">{period===900?'Misma apertura y cierre de Coinbase. Los motores con +min o 2:49 reciben datos posteriores.':'Última operación reciente de Coinbase antes de cada límite. Sin comparación directa con ventanas de 15 min.'} Empate cuenta como baja.</p>
 {period===900&&p&&(Object.keys(p.pairs).length?<table className="w-full text-left"><thead><tr><th>Motor</th><th>Comunes</th><th>V9 Global</th><th>Motor</th></tr></thead>
 <tbody>{Object.entries(p.pairs).map(([k,a])=><tr key={k}><td>{labels[k]??k}</td><td>{a.n}</td><td>{a.hits} · {pct(a.hits,a.n)}</td><td>{a.other} · {pct(a.other,a.n)}</td></tr>)}</tbody></table>:<p>Sin cierres comunes todavía.</p>)}
 </section>
 <section className={box}>
 <h2 className="font-semibold">Liquidez visible · últimos 10 min</h2>
 <p className="text-slate-400 my-2">Compras verdes y ventas rojas · 1 a 5 niveles por bolsa · BTC cada 10 s · Más reciente a la derecha</p>
 {['≥5','1–5','0.25–1','0–0.25','0–0.25','0.25–1','1–5','≥5'].map((v,i)=><div key={i} className="flex gap-px text-xs"><span className="w-20 shrink-0">{v} pb</span>{d.heatmap.map((h,j)=><span key={j} title={h[i]+' BTC'} style={{flex:1,background:i<4?'#2dd4bf':'#fb7185',opacity:.06+.94*Math.sqrt(h[i]/scale)}}/>)}</div>)}
 <p className="mt-3">Dispersión USD/USDT {d.spread??'—'} pb · Bybit futuros · Interés abierto {d.oi??'—'} · Financiación {d.rate==null?'—':(d.rate*100).toFixed(5)+'%'}</p>
 <table className="w-full text-left mt-3"><thead><tr><th>Fuente</th><th>Edad ms</th><th>Retraso ms</th><th>Descartes</th></tr></thead><tbody>
 {Object.entries(d.live).map(([k,a])=><tr key={k}><td>{a.ok?'🟢':'⚪'} {a.provider??k} {a.issue??(k==='Binance'&&!a.ok&&a.bookAge!=null&&a.bookAge<8000?'· libro activo, sin operación válida reciente':'')}</td><td>{a.age??'—'}</td><td>{a.lag??'—'}</td><td>{a.dropped}</td></tr>)}</tbody></table>
 <small>Retraso estimado de la última operación según los relojes de la bolsa y el servidor. Las fuentes grises pueden no estar disponibles.</small>
 </section>
 <section className={box}><h2 className="font-semibold mb-2">Últimas 24 ventanas · Chicago</h2>
 <table className="w-full text-left"><thead><tr><th>Inicio</th><th>V9</th><th>Difusión</th><th>IA</th><th>Base</th><th>Cierre</th><th>Resultado</th></tr></thead>
 <tbody>{p?.rows.map(x=><tr key={x.t}><td>{clock(x.t)}</td><td>{side(x.signal)}</td><td>{estimate(x.science?.diffusion)}</td><td>{estimate(x.science?.ai)}</td><td>{x.ref??'—'}</td><td>{x.final??'—'}</td><td>{x.signal==null?'Omitida':x.actual==null?'Sin cierre':x.signal===x.actual?'Acierto':'Fallo'}</td></tr>)}</tbody></table></section>
 </div></main>
}
