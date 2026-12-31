import ProView from './ProView'
import {useEffect,useState} from 'react'
import {useQuery} from '@tanstack/react-query'
import {motorNames} from './hourlyPerformance'
import './lab.css'

type Call={t:number;m:number;made:number;signal:number|null;reason:string;strength:number;support:number;votes:number;retreat:boolean;ref:number;price:number;actual:number|null;final:number|null}
type Feed={received?:number;error?:string;retry?:number;status:string;end:number;start:number;signal:number|null;low:number;high:number;through:number;hits:number;n:number}
type Summary={baselineHits:number;pairs:Record<string,{hits:number;n:number;v9:number}>;closed:number;pending:number;skipped:number}
type Report={server:number;updated:number;external:Record<string,Feed>;rows:Call[];summary:Record<number,Summary>}
const fmt=new Intl.DateTimeFormat('es-US',{timeZone:'America/Chicago',hour:'2-digit',minute:'2-digit',hourCycle:'h23'})
const clock=(t:number)=>fmt.format(t*1000)
const date=(t:number)=>new Date(t*1000).toLocaleDateString('es-US',{timeZone:'America/Chicago',day:'numeric',month:'short'})
const usd=(n:number)=>'$'+n.toLocaleString('en-US',{minimumFractionDigits:2,maximumFractionDigits:2})
const pct=(h:number,n:number)=>n?(100*h/n).toFixed(2)+' %':'—'
const modes=[5,10,13]
const label=(m:number)=>['V9-A','V9-B','V9-C'][modes.indexOf(m)]
const names:Record<string,string>={...motorNames,weighted:'70/20/10',historical:'Histórico 100 %',original:'Horario original',v7:'V7',v7_test:'V7 prueba'}
function name(k:string){
 const [m,id]=k.split('/')
 return k==='baseline'?'Dirección al corte':k==='v8'?'V8 · apertura':k==='opening'?'70/20/10 · apertura':(names[id]??id)+' · '+m+' min'
}
const direction=(n:number|null)=>n===null?'SIN SEÑAL':n?'↑ SUBE':'↓ BAJA'
function Link({url,text}:{url:string;text:string}){return <a target="_blank" href={url} rel="noreferrer">{text} ↗</a>}
function FeedInfo({feed}:{feed?:Feed}){
 return <small>{feed?.received?'Última lectura válida '+date(feed.received)+' Chicago':''}
 {feed?.error&&<> · {feed.error} · Reintento {feed.retry?clock(feed.retry):'pendiente'}</>}</small>
}
function Sources({feeds,now}:{feeds:Report['external'];now:number}){
 const {range,degen,terry}=feeds
 const [open,set]=useState(false)
 return <section><h2>Cuatro fuentes externas</h2>
 <p>Resultados de cada proveedor. Se mantienen separados de los votos y las estadísticas de Coinbase.</p>
 <div className="labGrid sources">
 <article><small>KALSHI · HISTORIAL</small><h3>DegenHedge</h3><FeedInfo feed={degen}/>
 {degen?.status==='ok'?<><strong>{pct(degen.hits,degen.n)}</strong><p>{degen.hits} aciertos · {degen.n-degen.hits} errores · hasta {date(degen.through)}</p></>:<p>Historial externo no disponible</p>}
 <PrivateAlerts/><Link text="Registro de DegenHedge" url="https://degenhedge.com/results/"/></article>
 <article><small>BINANCE · RANGO DE 15 MIN</small><h3>BtcForecaster</h3><FeedInfo feed={range}/>
 {range?.status==='ok'&&now<range.end?<><strong>{usd(range.low)} – {usd(range.high)}</strong><p>{clock(range.start)} – {clock(range.end)} · Rango estimado del 90 %. Sin señal direccional.</p></>:<p>Sin rango vigente</p>}
 <Link text="Datos de BtcForecaster" url="https://btcforecaster.com/"/></article>
 <article><small>POLYMARKET · APLICACIÓN</small><h3>BTC 15m Predictor</h3>
 <p>Vista del proveedor. La web no importa ni registra esas señales.</p>
 <button aria-expanded={open} onClick={()=>set(!open)}>{open?'Cerrar vista':'Ver predictor aquí'}</button> <Link text="Abrir original" url="https://adam01140114.github.io/btc-15m-predictor/"/></article>
 <article><small>POLYMARKET · API DE 15 MIN</small><h3>TerryCalls</h3><FeedInfo feed={terry}/>
 {terry?.status==='ok'&&now<terry.end?<><strong>{direction(terry.signal)}</strong><p>Cierre {clock(terry.end)} · Fuente TerryCalls</p></>:<p>{terry?.status==='key'?'Pendiente de clave de TerryCalls':'Sin datos vigentes'}</p>}
 <Link text="Acceso de TerryCalls" url="https://terrycalls.com/developers"/></article>
 </div>
 {open&&<iframe title="Aplicación externa BTC 15m Predictor" sandbox="allow-scripts allow-same-origin" referrerPolicy="no-referrer" src="https://adam01140114.github.io/btc-15m-predictor/"/>}
 </section>
}
export default function LabView({mode,pick}:{mode:number;pick:(m:number)=>void}){
 return <ProView research={mode===5?'a':mode===10?'b':'c'} onMode={m=>pick(m==='a'?5:m==='b'?10:13)}>
   <div id="research-more" style={{minWidth:0,overflowX:"auto"}}><LabExtras mode={mode} pick={pick}/></div>
 </ProView>
}
function LabExtras({mode,pick}:{mode:number;pick:(n:number)=>void}){
 const [tick,set]=useState(Date.now())
 useEffect(()=>{const id=setInterval(()=>set(Date.now()),1000);return()=>clearInterval(id)},[])
 const {data,isError,dataUpdatedAt}=useQuery<Report>({queryKey:['btc-lab'],queryFn:async()=>{
  const res=await fetch('/api/lab/status',{cache:'no-store',signal:AbortSignal.timeout(10000)})
  if(!res.ok)throw Error()
  return res.json()
 },refetchInterval:5000,retry:1})
 if(!data)return <div className="lab9">{isError?'Reconectando…':'Cargando V9…'}</div>
 const now=data.server+Math.max(0,tick-dataUpdatedAt)/1000
 const start=Math.floor(now/900)*900
 const stale=isError||!data.updated||now-data.updated>35
 const rows=data.rows??[]
 const summary=data.summary?.[mode],base=summary?.pairs.baseline
 return <div className="lab9"><div className="labBody">
 <small>BTC/USD · COINBASE · CHICAGO</small>
 <h1>V9 + Externos</h1><p>{clock(start)} – {clock(start+900)} · Referencia de apertura fija · Solo análisis</p>
 {stale&&<p role="alert">Esperando actualización del registro V9. Señales actuales ocultas.</p>}
 <div className="labGrid">{modes.map(m=>{
  const r=rows.find(x=>x.t===start&&x.m===m)
  const cut=start+60*m
  return <article key={m}><small>{label(m)} · {clock(cut)} · QUEDAN {15-m} MIN</small>
  <strong className={stale||r?.signal==null?'':r.signal?'rise':'fall'}>{stale?'SIN DATOS':r?direction(r.signal):now<cut?'EN ESPERA':now<cut+45?'CALCULANDO':'SIN REGISTRO'}</strong>
  {r&&!stale?<><p>Apertura {usd(r.ref)} · Corte {usd(r.price)}</p><p>Fuerza {r.strength.toFixed(2)} · {r.reason} · {r.support}/{r.votes} votos a favor</p><p>{r.retreat?'Retroceso detectado':'Sin retroceso fuerte'} · Fija hasta el cierre</p></>:<p>Observa los primeros {m} minutos.</p>}
  </article>
 })}</div>
 <details><summary>Cómo se filtran las señales</summary><p>V9 sigue la dirección frente a la apertura solo si el movimiento alcanza una desviación estimada para el tiempo restante, usando los últimos 60 retornos de un minuto. Exige al menos cuatro votos del minuto 5, dos tercios a favor y ningún retroceso fuerte en los últimos dos minutos. B y C actualizan el precio y el riesgo, mantienen los votos del minuto 5. La fuerza no es una probabilidad. BAJA incluye empate al cierre.</p></details>
 <div className="labTabs">{modes.map(m=><button key={m} aria-pressed={m===mode} onClick={()=>pick(m)}>{label(m)} · min {m}</button>)}</div>
 <section><h2>Comparación en vivo · {label(mode)}</h2>
 <p>{base?.n??0} señales cerradas · {summary?.skipped??0} abstenciones con cierre · {summary?.pending??0} sin cierre confirmado · Cobertura {pct(base?.n??0,summary?.closed??0)}</p>
 {summary?.closed>0&&<p>Sin filtro, seguir el movimiento al corte acertó {summary.baselineHits} de {summary.closed} ({pct(summary.baselineHits,summary.closed)}). Con filtro V9, {base?pct(base.hits,base.n):"sin señales cerradas"}.</p>}
 <p>Cada fila usa los mismos cierres y la misma referencia. Los motores de apertura y de minutos anteriores disponen de menos información. La dirección al corte coincide por diseño en las señales seleccionadas.</p>
 {base?<div className="labScroll"><table><thead><tr>{['Comparador','Comunes','Aciertos','Errores','Precisión','Aciertos V9','Errores V9','Precisión V9'].map(x=><th key={x}>{x}</th>)}</tr></thead><tbody>
 {Object.entries(summary.pairs).map(([k,v])=><tr key={k}><td>{name(k)}</td><td>{v.n}</td><td>{v.hits}</td><td>{v.n-v.hits}</td><td>{pct(v.hits,v.n)}</td><td>{v.v9}</td><td>{v.n-v.v9}</td><td>{pct(v.v9,v.n)}</td></tr>)}
 </tbody></table></div>:<p>Esperando la primera señal con cierre verificado. Las abstenciones no cuentan como fallos.</p>}
 </section>
 {isError||now-data.server>=15?<p>Reconectando fuentes externas…</p>:<Sources feeds={data.external} now={now}/>}
 <section><h2>Historial · {label(mode)}</h2><p>Últimos registros desde la activación · Chicago</p>
 <div className="labScroll"><table><thead><tr>{['Día','Inicio','Emitida','Decisión','Filtro','Referencia','Corte','Cierre','Resultado'].map(x=><th key={x}>{x}</th>)}</tr></thead>
 <tbody>{rows.filter(r=>r.m===mode).map(r=><tr key={r.t}><td>{date(r.t)}</td><td>{clock(r.t)}</td><td>{clock(r.made)}</td><td>{direction(r.signal)}</td><td>{r.reason}</td><td>{usd(r.ref)}</td><td>{usd(r.price)}</td><td>{r.final?usd(r.final):'—'}</td><td>{r.signal===null?'Abstención':r.actual===null?'Sin cierre':r.signal===r.actual?'Acierto':'Fallo'}</td></tr>)}</tbody></table></div></section>
 </div></div>
}

type DgState={status:string;updated:number;hits:number;n:number;rows:{end:number;side:string;actual:string|null;price:number|null}[]}
function PrivateAlerts(){
 const [open,show]=useState(false)
 const [key,setKey]=useState('')
 const [data,setData]=useState<DgState>()
 const [err,error]=useState('')
 const [img,draw]=useState('')
 const [busy,setBusy]=useState(false)
 const headers={Authorization:'Bearer '+key}
 useEffect(()=>{
  if(!key)return
  let stopped=false, timer:number, url=''
  async function poll(){
   try{
    const res=await fetch('/api/dg/status',{headers,cache:'no-store'})
    if(!res.ok)throw Error(res.status===403?'Clave del panel incorrecta':'Servicio no disponible')
    const d:DgState=await res.json()
    if(stopped)return
    setData(d);error('')
    if(d.status==='esperando QR'){
     const q=await fetch('/api/dg/qr',{headers,cache:'no-store'})
     if(q.ok){
      const blob=await q.blob()
      if(stopped)return
      URL.revokeObjectURL(url);url=URL.createObjectURL(blob);draw(url)
     }
    }else draw('')
   }catch(e){if(!stopped){error(String(e));draw('');setData(undefined)}}
   if(!stopped)timer=window.setTimeout(poll,4000)
  }
  void poll()
  return ()=>{stopped=true;clearTimeout(timer);URL.revokeObjectURL(url)}
 },[key])
 function close(){setKey('');setData(undefined);error('');draw('');show(false)}
 const side=(v:string)=>v==='UP'?'↑ SUBE':'↓ BAJA'
 const now=Date.now()/1000
 const live=data?.rows.find(r=>now<r.end&&now>=r.end-900)
 return <div style={{margin:'12px 0'}}>
 <button onClick={()=>open?close():show(true)}>{open?'Cerrar vista privada':'Telegram · Alertas privadas'}</button>
 {open&&!key&&<form onSubmit={e=>{e.preventDefault();setKey(String(new FormData(e.currentTarget).get('key')).trim())}}>
 <p>Clave privada DG_PANEL_KEY de Railway</p>
 <input style={{maxWidth:'100%'}} type="password" autoComplete="off" name="key" required aria-label="Clave del panel privado"/><button>Entrar</button></form>}
 {err&&<p role="alert">{err}</p>}
 {data&&<>
 <p>Telegram · {data.status} {data.updated>0&&' · última lectura '+clock(data.updated)}</p>
 {data.status!=='conectado'&&!img&&<button disabled={busy} onClick={async()=>{
 setBusy(true)
 try{const r=await fetch('/api/dg/link',{method:'POST',headers});if(!r.ok)error('Revisa la configuración en Railway')}
 finally{setBusy(false)}
 }}>Vincular Telegram</button>}
 {img&&<><p>Telegram → Ajustes → Dispositivos → Vincular dispositivo. Escanea solo desde tu cuenta.</p>
 <img alt="Vinculación privada de Telegram" src={img} style={{background:'white',width:'100%',maxWidth:330,height:'auto'}}/></>}
 {data.status==='conectado'&&<strong>{now-data.updated>60?'DATOS ATRASADOS':live?side(live.side)+' · '+clock(live.end):'SIN ALERTA VIGENTE'}</strong>}
 <p>{data.hits} aciertos · {data.n-data.hits} errores · {pct(data.hits,data.n)}</p>
 <details><summary>Cierres de Telegram · Chicago</summary>
 {data.rows.map(r=><p key={r.end}>{date(r.end)} {clock(r.end)} · {side(r.side)} · {r.price===null?'—':usd(r.price)} · {r.actual?r.actual===r.side?'Acierto':'Error':'Sin resultado'}</p>)}</details>
 </>}
 </div>
}
