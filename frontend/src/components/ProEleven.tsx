import {useQuery} from '@tanstack/react-query'

type Row={t:number;made:number;signal:number|null;other:number|null;ref:number|null;final:number|null;y:number|null;reason?:string;ms?:number}
type Extra={leader:string|null;lag:number|null;state:string;vol:number;flow:number;bid:number;ask:number;fleeting:number;futures:boolean;longs:number;shorts:number;active:number;turnN:number}
type Item=Row&{factors?:Record<string,number|null>;detail?:Extra;zones?:number[][]}
type Info={server:number;offline?:boolean;samples:number;live:{mids:Record<string,number>;depth:Record<string,number[]>;provider:string|null;futures:boolean};external:Record<string,{label?:string;error?:string;seen:number}>;n:number;v11:number;v10:number;closed:number;hits:number;skipped:number;last:Item|null;rows:Row[];ab:Record<string,{n:number;helped:number;hurt:number}>}
const label:Record<string,string>={lead:'Adelanto entre bolsas',absorb:'Absorción y reposición',cascade:'Ráfaga de liquidaciones',turn:'Cambio de vela',regime:'Régimen de mercado',ofi:'Desequilibrio de órdenes',depth:'Profundidad del libro',fleeting:'Órdenes fugaces'}
const time=(t:number)=>new Date(t*1000).toLocaleTimeString('es-US',{timeZone:'America/Chicago',hour12:false})
const percent=(h:number,n:number)=>n?(100*h/n).toFixed(1)+' %':'—'
const box='rounded-xl bg-slate-900 border border-slate-700 p-4 overflow-x-auto'
const note='mt-2 text-slate-400 text-xs'
function Signal({v}:{v?:number|null}){
 return <b style={{color:v===1?'#5eead4':v===0?'#fda4af':'#94a3b8'}}>{v===1?'SUBE':v===0?'BAJA':'—'}</b>
}
export default function ProEleven(){
 const q=useQuery({queryKey:['btc-v11'],queryFn:async():Promise<Info>=>{
  const r=await fetch('/api/pro-v11/status',{cache:'no-store',signal:AbortSignal.timeout(5000)})
  if(!r.ok)throw Error()
  return r.json()
 },retry:1,refetchInterval:q=>{const m=(q.state.data?.server??0)%900;return m<22||m>900-4?300:2500}})
 const d=q.data
 if(!d||q.isError||d.offline)return <div className="p-6">PRO V11 Global · {q.isLoading?'Conectando…':'Esperando datos recientes del colector'}</div>
 const t=Math.floor(d.server/900)*900
 const a=d.last?.t===t?d.last:null
 const info=a?.detail
 const zones=a?.zones??[]
 const max=Math.max(.01,...zones.map(v=>v[1]))
 return <main className="min-h-0 overflow-auto text-sm text-slate-200"><div className="max-w-6xl mx-auto p-3 space-y-3">
 <section className={box}>
 <div className="flex flex-wrap justify-between gap-2 text-sky-300"><b>PRO V11 GLOBAL · BTC / USD</b><span>Experimental · Sin órdenes</span></div>
 <h1 className="mt-3 text-2xl font-semibold">{time(t)} – {time(t+900)} · Chicago</h1>
 <div className="flex flex-wrap items-baseline gap-5 my-3"><span className="text-3xl">V11 <Signal v={a?.signal}/></span><span>V10 <Signal v={a?.other}/></span><span>Base Coinbase {a?.ref??'—'} USD</span></div>
 {a?.signal!=null?<p>Señal fija a +{(a.made-t).toFixed(3)} s · Cálculo {a.ms} ms · {info?.state}</p>:<p>{a?.reason??'Esperando el siguiente corte'} · Próxima apertura {time(t+900)}</p>}
 <div className="flex flex-wrap gap-2 my-3">{['Coinbase','Kraken','Bitstamp','Binance','OKX','Bybit'].map(k=><span key={k} className="rounded-md bg-slate-800 px-2 py-1"><span style={{color:d.live.mids[k]?'#5eead4':'#94a3b8'}}>● </span>{k==='Binance'?d.live.provider??k:k}</span>)}</div>
 <p>{Object.keys(d.live.mids).length}/6 bolsas · {d.samples}/1800 muestras de medio segundo · Bybit futuros {d.live.futures?'activo':'sin datos recientes'}</p>
 <p className={note}>Profundidad actual por lado · {Object.entries(d.live.depth).map(([k,v])=>k+' '+v[0]+' niveles').join(' · ')||'sin libro profundo reciente'}</p>
 </section>
 <section className={box}>
 <h2 className="text-lg font-semibold">V11 frente a V10 · {d.n} cierres comunes</h2>
 <div className="grid grid-cols-2 gap-3 mt-3">{[['V11',d.v11],['V10',d.v10]].map(([name,h])=><div key={name} className="rounded-lg bg-slate-800 p-3"><strong>{name} · {percent(Number(h),d.n)}</strong><p>{h} aciertos · {d.n-Number(h)} fallos</p></div>)}</div>
 <p className={note}>Últimos 30 días · Misma apertura, referencia y cierre de Coinbase. Si el precio empata se cuenta como baja. V11 en total · {d.hits}/{d.closed} aciertos · {d.skipped} omitidas.</p>
 {!d.n&&<p className="mt-2">Aún no hay resultados comparables.</p>}
 </section>
 <section className={box}>
 <h2 className="text-lg font-semibold">Qué aportó cada indicador</h2>
 <p className={note}>La lectura es la de la apertura. Un valor positivo favorece la subida. Cada fila compara V11 con el mismo cálculo sin ese indicador.</p>
 <table className="w-full whitespace-nowrap text-left mt-3"><thead><tr>{['Indicador','Lectura','Cierres','Ayudó','Perjudicó'].map(k=><th key={k} className="pr-4">{k}</th>)}</tr></thead><tbody>
 {Object.entries(d.ab).map(([k,s])=><tr key={k} className="border-t border-slate-700"><td className="py-2 pr-4">{label[k]??k}</td><td>{a?.factors?.[k]?.toFixed(3)??'—'}</td><td>{s.n}</td><td>{s.helped}</td><td>{s.hurt}</td></tr>)}</tbody></table>
 {info&&<div className="mt-3 space-y-1"><p>Adelanto observado · {info.leader?info.leader+' · '+info.lag+' ms':'sin líder estable'} · Cambio de vela · {info.turnN} ventanas anteriores, mínimo 48</p>
 <p>Reposición estimada en BTC · compra {info.bid.toFixed(3)} · venta {info.ask.toFixed(3)} · volumen fugaz {info.fleeting.toFixed(3)}</p>
 <p>Liquidaciones Bybit en 60 s · {info.futures?'largos '+info.longs.toFixed(3)+' BTC · cortos '+info.shorts.toFixed(3)+' BTC':'sin cobertura'}</p></div>}
 <p className={note}>La reposición y las retiradas rápidas son indicios. El libro público no identifica órdenes ocultas ni demuestra manipulación.</p>
 </section>
 <section className={box}><h2 className="text-lg font-semibold">Zonas hipotéticas de liquidación</h2>
 <p className={note}>Escenarios a 25×, 50× y 100× sin margen de mantenimiento. Intensidad según volumen al contado cerca del precio de entrada supuesto. No representan posiciones reales.</p>
 {zones.length?[...zones].sort((b,c)=>c[0]-b[0]).map(([px,v])=><div key={px} className="flex gap-2 items-center mt-1"><span className="w-24">{px} USD</span><div className="flex-1"><div style={{height:12,width:100*v/max+'%',background:px>(a?.ref??0)?'#fb7185':'#2dd4bf'}}/></div><span>{Math.round(100*v/max)} %</span></div>):<p className="mt-2">Pendiente de una apertura con datos suficientes.</p>}</section>
 <section className={box}><h2 className="text-lg font-semibold">Contexto externo</h2>
 <p className={note}>Solo observación. Los datos externos se guardan por separado y no votan. Las salidas en cadena pueden incluir cambio y no identifican al destinatario.</p>
 {Object.entries(d.external).map(([k,v])=><p className="mt-2" key={k}><b>{k}</b> · {v.label??'Sin datos disponibles'} · {time(v.seen)}</p>)}</section>
 <section className={box}><h2 className="font-semibold mb-2">Últimas 96 ventanas · Chicago</h2>
 <table className="w-full text-left whitespace-nowrap"><thead><tr>{['Inicio','V11','V10','Base','Cierre','V11 real'].map(k=><th key={k} className="pr-4">{k}</th>)}</tr></thead><tbody>
 {d.rows.map(x=><tr key={x.t}><td>{time(x.t)}</td><td><Signal v={x.signal}/></td><td><Signal v={x.other}/></td><td>{x.ref??'—'}</td><td>{x.final??'—'}</td><td>{x.signal==null?x.reason:x.y==null?'Sin cierre':x.y===x.signal?'Acierto':'Fallo'}</td></tr>)}</tbody></table></section>
 </div></main>
}
