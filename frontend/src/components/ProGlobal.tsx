import {useQuery} from '@tanstack/react-query'
import {labels} from './ProResearch'

type Pair={n:number;base:number;globalHits:number;consensus:number}
type Call={t:number;made:number;signal:number|null;y:number|null;ref?:number;final:number|null;ms?:number;workers?:number;trained?:number;reason?:string;venues?:number;scores?:Record<string,number>;margins?:Record<string,number>}
type Feed={ok:boolean;lag:number|null;provider?:string}
type Report={server:number;offline?:boolean;reason?:string;feeds:{samples?:number;price?:number;venues?:number;live?:Record<string,Feed>};engines?:string[];rows?:Call[];n:number;hits:number;skipped:number;pairs?:Record<string,Pair>}
const names:Record<string,string>={...labels,price_score:'V6 · Precio',attention_score:'V6 · Atención',joint15:'V6 · Conjunto 15m',v8_cat:'V8 · CatBoost',v8_log:'V8 · Logística',global:'V9 Global',ai:'V9 Global · IA',diffusion:'V9 Global · Difusión'}
const clock=(t:number)=>new Date(t*1000).toLocaleTimeString('es-US',{timeZone:'America/Chicago',hour12:false})
const pct=(n:number,total:number)=>total?(100*n/total).toFixed(1)+' %':'—'
const card='rounded-xl border border-slate-700 bg-slate-900 p-4 overflow-x-auto'
function Side({v}:{v?:number|null}){
 return <span style={{color:v===1?'#5eead4':v===0?'#fda4af':'#94a3b8'}}>{v===1?'SUBE':v===0?'BAJA':'—'}</span>
}
export default function ProGlobal(){
 const q=useQuery({queryKey:['pro-v10'],queryFn:async():Promise<Report>=>{
  const r=await fetch('/api/pro-v10/status',{cache:'no-store',signal:AbortSignal.timeout(4000)})
  if(!r.ok)throw Error()
  return r.json()
 },refetchInterval:q=>{const m=(q.state.data?.server??0)%900;return m<22||m>900-4?300:2500},retry:1})
 const d=q.data
 if(!d||q.isError||d.offline)return <div className="p-6">PRO V10 Global · {q.isLoading?'Conectando…':'Sin datos recientes del proceso V10'}</div>
 const t=Math.floor(d.server/900)*900
 const row=d.rows?.find(r=>r.t===t)
 const ids=[...new Set([...Object.keys(row?.scores??{}),...Object.keys(d.pairs??{}),...(d.engines??[])])]
 const warm=(d.feeds.samples??0)<1068
 const waiting=d.reason||'Esperando señales de apertura'
 return <main className="min-h-0 overflow-auto text-slate-200 text-sm">
 <div className="mx-auto max-w-6xl p-3 space-y-3">
 <section className={card}>
 <div className="flex flex-wrap justify-between gap-2 text-sky-300"><b>PRO V10 GLOBAL · BTC / USD</b><span>Experimental · Sin órdenes</span></div>
 <h1 className="mt-3 text-2xl font-semibold">{clock(t)} – {clock(t+900)} · Chicago</h1>
 <div className="my-3 text-3xl font-bold" aria-live="polite">{row?.signal!=null?<Side v={row.signal}/>:row?.reason??waiting}</div>
 {row?.signal!=null?<div>Base Coinbase {row.ref} USD · {Object.keys(row.scores??{}).length} variantes · {row.venues}/6 bolsas al corte · {row.trained} ajustes aprendidos
 <div>Señal fija a +{(row.made-t).toFixed(3)} s · Procesamiento {row.ms} ms · {row.workers} procesos efectivos</div><div>V8 se publica desde +25 s y queda fuera del plazo de apertura de 18 s.</div></div>:<p>Se requiere cobertura de las seis bolsas al corte. Plazo máximo de apertura de 18 segundos.</p>}
 </section>
 <section className={card}>
 <div className="flex flex-wrap justify-between gap-2"><b>Mercado en vivo · {d.feeds.venues??'—'}/6</b><span>Coinbase {d.feeds.price??'—'} USD</span></div>
 <div className="flex flex-wrap gap-2 my-3">{Object.entries(d.feeds.live??{}).map(([k,v])=><span className="rounded-md bg-slate-800 px-2 py-1" key={k}><span style={{color:v.ok?'#5eead4':'#94a3b8'}}>●</span> {v.provider??k} {v.lag!=null?v.lag+' ms':''}</span>)}</div>
 <p className="text-slate-400">{!d.feeds.live?'Fuentes sin actualización reciente':warm?'Recopilando '+d.feeds.samples+'/1068 muestras':'Ventana previa de 17 min 48 s'} · Retraso estimado de la última operación. Los cambios en vivo no alteran la señal fija.</p>
 </section>
 <section className={card}>
 <h2 className="font-semibold text-lg">Comparación · 30 días · {pct(d.hits,d.n)}</h2>
 <p>{d.hits} aciertos · {d.n-d.hits} fallos · {d.skipped} omitidas</p>
 <p className="my-2 text-slate-400">Cada variante combina la salida original con los indicadores globales. El consenso da el mismo peso a cada familia. Cada fila usa únicamente cierres comunes de Coinbase. Empate de precio cuenta como baja.</p>
 <table className="w-full text-left whitespace-nowrap"><thead><tr>{['Motor','Original','Variante V10','Comunes','% original','% variante','% consenso'].map(k=><th className="py-2 pr-4" key={k}>{k}</th>)}</tr></thead>
 <tbody>{ids.map(k=>{
  const p=row?.scores?.[k],v=row?.margins?.[k],a=d.pairs?.[k]
  return <tr className="border-t border-slate-800" key={k}><td className="pr-3 py-2">{names[k]??k}</td>
  <td><Side v={p==null?null:Number(p>=.5)}/></td><td><Side v={v==null?null:Number(v>=0)}/></td>
  <td>{a?.n??0}</td><td>{a?pct(a.base,a.n):'—'}</td><td>{a?pct(a.globalHits,a.n):'—'}</td><td>{a?pct(a.consensus,a.n):'—'}</td></tr>
 })}</tbody></table>
 <small>— indica señal ausente o sin cierres. El ajuste individual comienza tras 80 cierres por variante. Los motores diferidos no votan en la apertura.</small>
 </section>
 <section className={card}><h2 className="font-semibold mb-2">Últimas 96 ventanas · Chicago</h2>
 <table className="w-full text-left"><thead><tr><th>Inicio</th><th>V10</th><th>Base</th><th>Cierre</th><th>Resultado</th></tr></thead>
 <tbody>{d.rows?.map(x=><tr key={x.t}><td>{clock(x.t)}</td><td><Side v={x.signal}/></td><td>{x.ref??'—'}</td><td>{x.final??'—'}</td><td>{x.signal==null?x.reason:x.y==null?'Sin cierre':x.y===x.signal?'Acierto':'Fallo'}</td></tr>)}</tbody></table>
 {!d.rows?.length&&<p className="mt-2 text-slate-400">Todavía no se ha registrado una apertura.</p>}</section>
 </div></main>
}
