import {BTC_STREAM_URL,type LiveFeed,fetchBtcMarket,fetchBtcCandles,fetchLiveFeed} from '../api'
import {useEffect,useState,useRef} from 'react'
import {useQuery} from '@tanstack/react-query'
import './v13.css'
type Feed={status:string;received?:number;end:number;start?:number;low?:number;high?:number;signal?:number|null;at?:number;chance?:number;error?:string;early?:boolean}
type Chart={t:number;ref?:number;updated:number;chart:number[][];market:{price?:number;rate?:number;oi?:number;heat:number[];cvd:number;book:number;liq:number;big:number;live:Record<string,{ok:boolean}>}}

type Mark={pro?:number|null;v12?:number|null;source?:string;terry?:Feed;range?:Feed;selected?:string[];t:number;ref?:number;signal:number|null;p?:number;status:string;reason?:string;
  y:number|null;final?:number;price?:number;ms:number;votes?:Record<string,number>;
  factors?:Record<string,number|null>;deep?:Record<string,number[]>;leader?:string;cvd?:number;oi?:number;big?:number;liq?:number}
type Band={start:number;end:number;low:number;high:number;updated:number;venues:number;samples:number;priceAt:number}
type State={dynamic?:Band;lastRange?:Feed;coverage?:{n:number;blue:number;purple:number};research?:{t:number;updated:number;n:number;up:number;down:number;prob?:number;band?:number[];ref?:number};block?:{updated:number;height:number;ts:number;hash:string;count:number;large:number;largest:number};trial?:{early:boolean;seen:number;checks:number;brier:number[]}[];marketView?:Chart;external?:{range?:Feed;terry?:Feed};source?:string|null;proCount?:number|null;server:number;updated:number;n:number|null;venues:number;observed:number;history:Mark[];
  hits:number;total:number;trades:number;pnl:number;pairs:Record<string,number[]>;hours:Record<string,number[]>}
const pct=(v?:number)=>v==null?'—':(100*v).toFixed(1)+'%'
// Reuse formatters across all ticks, candles and historical rows.
const dollars=new Intl.NumberFormat('en-US',{style:'currency',currency:'USD'})
const usd=(v?:number)=>v==null?'—':dollars.format(v)
const chicago=new Intl.DateTimeFormat('es-ES',{timeZone:'America/Chicago',day:'2-digit',month:'2-digit',hour:'2-digit',minute:'2-digit'})
const time=(t:number)=>chicago.format(t*1000)
const full=(x?:number)=>x==null||!Number.isFinite(x)?"—":time(x)+":"+String(Math.floor(x)%60).padStart(2,"0")
const mm=(s:number)=>[Math.floor(s/60),Math.floor(s%60)].map(x=>String(x).padStart(2,'0')).join(':')
const direction=(r:Mark)=>r.signal==null?r.status:r.signal?'SUBE':'BAJA'
const names:Record<string,string>={lead:'Adelanto entre bolsas',absorb:'Absorción',cascade:'Liquidaciones en cadena',regime:'Régimen',ofi:'OFI',depth:'Profundidad',fleeting:'Órdenes fugaces',refill:'Reposición',oi:'Cambio de interés abierto',kalman:'Kalman',markov:'Markov bayesiano',entropy:'Entropía'}
const flex={display:'flex',flexWrap:'wrap' as const,gap:14,alignItems:'center'}
// One push connection per mounted panel. Keep REST available on blocked or stalled streams.
function useMarketPush(){
  const [frame,setFrame]=useState<LiveFeed>()
  useEffect(()=>{
    if(typeof EventSource==='undefined')return
    let source:EventSource|undefined, watchdog=0,retry=0,delay=500,last=0
    function reconnect(){
      source?.close()
      source=undefined
      clearTimeout(watchdog)
      clearTimeout(retry)
      retry=window.setTimeout(connect,delay)
      delay=Math.min(10000,delay*2)
    }
    function arm(){
      clearTimeout(watchdog)
      watchdog=window.setTimeout(reconnect,3500)
    }
    function connect(){
      let stream:EventSource
      try{stream=source=new EventSource(BTC_STREAM_URL)}catch{reconnect();return}
      arm()
      stream.onerror=()=>{if(source===stream)reconnect()}
      stream.onmessage=e=>{
        if(source!==stream)return
        let data:LiveFeed
        try{data=JSON.parse(e.data)}catch{return}
        if(!Number.isFinite(data?.server_at)||data.server_at<=last)return
        last=data.server_at
        delay=500
        arm()
        setFrame(data)
      }
    }
    connect()
    return ()=>{source?.close();source=undefined;clearTimeout(watchdog);clearTimeout(retry)}
  },[])
  return frame
}

function useTrade(){
  const [price,setPrice]=useState<{ts:number;value:number}|null>(null)
  useEffect(()=>{
    let ws:WebSocket|undefined, retry=0, expire=0, guard=0, stopped=false, id=0, raf=0,delay=300
    let pending:{ts:number;value:number}|undefined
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
        if(m.type==='heartbeat'){arm();delay=300;return}
        if(m.type!=='match'||!(m.trade_id>id)||!(Number(m.price)>0)||!(Math.abs(Date.now()-Date.parse(m.time))<5000))return
        id=m.trade_id
        pending={ts:Date.parse(m.time)/1000,value:Number(m.price)}
        if(!raf)raf=requestAnimationFrame(()=>{raf=0;if(pending&&!stopped)setPrice(pending)})
        clearTimeout(expire)
        expire=window.setTimeout(()=>setPrice(null),5000)
      }
      socket.onclose=()=>{if(!stopped){clearTimeout(guard);retry=window.setTimeout(start,delay);delay=Math.min(delay*2,8000)}}
    }
    start()
    return ()=>{stopped=true;cancelAnimationFrame(raf);clearTimeout(retry);clearTimeout(expire);clearTimeout(guard);ws?.close()}
  },[])
  return price
}
function Details({r}:{r:Mark}){
  return <div style={{display:'grid',gap:8,padding:'10px 0'}}>
    <span>Modelo · {r.source??'—'}</span>
    {r.terry&&<span>TerryCalls · {r.terry.signal==null?'Sin señal':r.terry.signal?'SUBE':'BAJA'} {pct(r.terry.chance)} · {r.terry.early?'antes del corte':'posterior al corte'} · recibido {full(r.terry.received)}</span>}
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
  const push=useMarketPush()
  const streaming=!!push&&Math.abs(now-push.server_at)<2.5
  const feed=useQuery({queryKey:['btc-live-fallback'],queryFn:fetchLiveFeed,refetchInterval:streaming?false:1000,retry:false})
  const live=push&&push.server_at>=(feed.data?.server_at??0)?push:feed.data
  const stamp=live?.spot_trade_at
  const relay=live?.spot_fresh&&live.spot&&live.spot>0&&stamp!=null&&stamp>=t&&stamp<t+900&&now-stamp<5&&stamp<=now+2?{ts:stamp,value:live.spot}:null
  const best=relay&&(!direct||relay.ts>direct.ts)?relay:direct
  const market=chart?.market,price=best?.value??market?.price,ref=current?.ref??chart?.ref
  const route=!best?'Panel':best===direct?'Directo':live===push?'Flujo servidor':'Respaldo'
  const eventAt=best?.ts??chart?.updated
  const precision=(ts?:number)=>ts==null?'—':full(ts)+'.'+String(Math.floor(ts*1000)%1000).padStart(3,'0')
  const diff=price&&ref?price-ref:null
  const ext=ok?s.external:undefined
  const valid=(f?:Feed)=>f?.status==='ok'&&f.end===t+900?f:undefined
  const [bands,setBands]=useState<[Band|null,Feed|null]>([null,null])
  useEffect(()=>{
    if(typeof EventSource==='undefined')return
    const channel=new EventSource('/api/pro-v13/bands')
    channel.onmessage=e=>{
      try{
        const frame=JSON.parse(e.data)
        if(Array.isArray(frame)&&frame.length===2)setBands([frame[0],frame[1]])
      }catch{return}
    }
    return ()=>channel.close()
  },[])
  const forecast=[s?.external?.range,bands[1],s?.lastRange]
    .filter((r):r is Feed=>!!r&&r.status==='ok'&&!!r.start&&r.start<=now+2&&r.end-r.start===900&&!!r.low&&!!r.high&&r.low<r.high)
    .sort((a,b)=>b.end-a.end||(b.received??0)-(a.received??0))[0] as Feed|undefined
  const band=[bands[0],s?.dynamic].filter((r):r is Band=>!!r&&r.start===t&&r.end===t+900&&r.updated<=now+2&&now-r.updated<3&&now-r.priceAt<5&&r.low>0&&r.high>r.low)
    .sort((a,b)=>b.updated-a.updated)[0] as Band|undefined
  const expired=!!forecast&&now>=forecast.end
  const range=forecast?.start===t&&!expired?forecast:undefined,terry=valid(ext?.terry)
  const overlap=forecast&&!expired&&band?Math.max(0,Math.min(band.high,forecast.high!)-Math.max(band.low,forecast.low!))/
      (Math.max(band.high,forecast.high!)-Math.min(band.low,forecast.low!)):undefined
  const agreement=overlap==null?'Esperando':overlap>=.7?'Alta':overlap>=.3?'Media':'Divergencia'
  const violet='#d4a1ff',azure='#62aaff'
  const windowLabel=!forecast?'Esperando datos':expired?'Vencida':range?'Misma ventana':'Otra ventana'
  const retained=expired?' · vencido':''
  const research=s?.research?.t===t&&now-s.research.updated<7?s.research:null
  const block=s?.block&&now-s.block.updated<135?s.block:null
  const [period,change]=useState<'1m'|'5m'|'15m'>('1m')
  const bars=useQuery({queryKey:['btc-candles',period,'1d'],queryFn:()=>fetchBtcCandles(period,'1d'),refetchInterval:5000,retry:1})
  const confirmed=[live?.market_fresh&&now-(live.market_observed_at??0)<15?live.market:null,live?.kalshi_target].find(x=>x?.ticker.startsWith('KXBTC15M-')&&Date.parse(x.open_time)===t*1000&&Date.parse(x.close_time)===(t+900)*1000&&x.floor_strike>0)
  // At rollover request the validated strike immediately. The server shares
  // its cache and rate limits across viewers. Never carry a strike across windows.
  const opening=useQuery({queryKey:['v13-opening',t],queryFn:fetchBtcMarket,
    enabled:!confirmed,refetchInterval:!confirmed?2000:false,retry:false})
  const candidate=opening.data?.market
  const target=confirmed??(candidate?.ticker.startsWith('KXBTC15M-')&&candidate.floor_strike>0&&
    Date.parse(candidate.open_time)===t*1000&&Date.parse(candidate.close_time)===(t+900)*1000?candidate:null)
  const strike=target?.floor_strike
  const step=period==='1m'?60:period==='5m'?300:900
  const start=t+900-step*15
  const bucket=best?Math.floor(best.ts/step)*step:undefined
  const extremes=useRef<{bucket:number;step:number;high:number;low:number}|undefined>(undefined)
  useEffect(()=>{
    if(!best||bucket==null)return
    const old=extremes.current
    extremes.current=old&&old.bucket===bucket&&old.step===step?
      {...old,high:Math.max(old.high,best.value),low:Math.min(old.low,best.value)}:
      {bucket,step,high:best.value,low:best.value}
  },[best?.ts,best?.value,bucket,step])
  const prior=extremes.current?.bucket===bucket&&extremes.current?.step===step?extremes.current:undefined
  const candles=(bars.data??[]).filter(b=>b.time>=start&&b.time<=now&&b.low>0&&b.high>=b.low).sort((a,b)=>a.time-b.time).map(b=>{
    // Only the active candle changes. Volume comes exclusively from Coinbase.
    if(!best||b.time!==bucket||b.time+step<=now)return b
    return {...b,close:best.value,high:Math.max(b.high,best.value,prior?.high??b.high),low:Math.min(b.low,best.value,prior?.low??b.low)}
  })
  const [cursor,setCursor]=useState<number>()
  const pick=candles.find(b=>b.time===cursor)
  const [focus,select]=useState<string>()
  const levels:[string,number|undefined,string][]=[['BTCF máx.'+retained,forecast?.high,violet],['V13 máx.',band?.high,azure],['V13 mín.',band?.low,azure],['BTC',price,'#49ebff'],['Kalshi',strike,'#ffcb58'],['Apertura',ref,'#b6c9e5'],['BTCF mín.'+retained,forecast?.low,violet]]
  const lines=levels.filter((l):l is [string,number,string]=>!!l[1]).sort((a,b)=>b[1]-a[1])
  const values=[...candles.flatMap(b=>[b.low,b.high]),...lines.map(l=>l[1])]
  const lo=Math.min(...values),hi=Math.max(...values)
  const y=(p:number)=>hi===lo?156:288-260*(p-lo)/Math.max(hi-lo,.01)
  const x=(ts:number)=>14+((ts-start)/step+.5)*40
  const maxVolume=Math.max(.0001,...candles.map(b=>b.volume||0))
  let prev=-20
  const tags=lines.map(([,p],i)=>prev=Math.min(310-(lines.length-i-1)*32,Math.max(prev+32,y(p))))
  const clock=(ts?:number)=>ts==null?'—':full(ts).slice(-8)
  const delta=(a?:number,b?:number)=>a==null||b==null?'—':(a>b?'+':'')+usd(a-b)
  const hours=Array.from({length:24},(_,i)=>{
    const h=String(i).padStart(2,'0'),[a,n]=s?.hours?.[h]??[0,0],p=n?a/n:0
    const rank=n?(p+1.9208/n-1.96*Math.sqrt((p*(1-p)+.9604/n)/n))/(1+3.8416/n):0
    return {h,a,n,p,rank,i}
  })
  const top=hours.filter(h=>h.n>=4).sort((a,b)=>b.rank-a.rank).slice(0,5)
  const votes=Object.values(current?.votes??{})
  const confidence=current?.signal==null||current.p==null?undefined:current.signal?current.p:1-current.p
  const hist=s?.history??[]
  const unavailable=(f?:Feed)=>!f?'Esperando datos':f.status==='key'?'Requiere clave':f.end<=now?'Vencida':f.error||'Otra ventana'
  const info=(f?:Feed)=>f?<p>Última lectura {full(f.received)} · {f.error?'Reintento · '+f.error:'Chicago'}</p>:null
  const tile=(name:string,value:React.ReactNode,detail:React.ReactNode,color='#f1f6ff')=><details key={name} className="tile"><summary>{name}<strong style={{color}}>{value}</strong></summary><div>{detail}</div></details>
  const hourCard=({h,a,n,p,i}:typeof hours[number])=>tile(h+':00 – '+String((i+1)%24).padStart(2,'0')+':00',n?<>{pct(p)} <small>{a}/{n}</small><progress value={p} max={1}/></>:'—',<>{n-a} fallos · {n} señales evaluadas{(['pro','v12'] as const).map(k=>{
    const rows=hist.filter(r=>clock(r.t).slice(0,2)===h&&r.signal!=null&&r.y!=null&&r[k]!=null)
    return <p key={k}>{k==='pro'?'PRO 3':'V12'} · {rows.filter(r=>r[k]===r.y).length}/{rows.length} · V13 {rows.filter(r=>r.signal===r.y).length}/{rows.length} en cortes comunes recientes</p>
  })}</>,'#44efc0')
  const up=votes.filter(v=>v>=.5).length
  const active=lines.find(l=>l[0]===focus)
  const paint=(ts:number)=>setCursor(ts)
  return <main className="v13"><div>
    <header className="pair"><b>₿　PRO V13　·　GLOBAL INTELLIGENCE</b><span>Chicago · {full(now)} · {ok?'En línea':'Reconectando'}</span></header>
    <div className="duo">
      {tile('CONTRATO V13 · 15 MIN',<>{clock(t)} → {clock(t+900)} <em>{mm(Math.ceil(t+900-now))}</em><small>Corte {clock(t+180)} · {wait>0?'en '+mm(Math.ceil(wait)):'al cierre'}</small></>,<>Cuenta atrás hasta el cierre · Hora de Chicago · {full(t)}</>)}
      {tile('BTC FORECASTER · RANGO 90 %',<>{clock(forecast?.start)} → {clock(forecast?.end)} <em>{forecast?.end&&forecast.end>now?mm(Math.ceil(forecast.end-now)):'—'}</em><small>Última lectura {clock(forecast?.received)} · {windowLabel}</small></>,<>{full(forecast?.start)} → {full(forecast?.end)} · {usd(forecast?.low)} – {usd(forecast?.high)} {info(forecast)}</>,violet)}
    </div>
    <div className="trade13">
    <section><div className="pair"><h4>BTC/USD · Coinbase</h4><div>{(['1m','5m','15m'] as const).map(k=><button key={k} aria-pressed={period===k} onClick={()=>{change(k);setCursor(undefined)}}>{k}</button>)}</div></div>
    <small>Velas · Volumen BTC al {clock(bars.dataUpdatedAt?bars.dataUpdatedAt/1000:undefined)} · Chicago · {bars.isError?'Error de actualización':!candles.length?'Sin velas':now-candles[candles.length-1].time>step+60?'Lectura atrasada':'Última vela '+clock(candles[candles.length-1].time)}</small>
    <div className="plot13"><svg viewBox="0 0 760 414" aria-label="Velas Coinbase en USD" style={{touchAction:'pan-y'}} onPointerMove={e=>{if(e.pointerType==='mouse'){const box=e.currentTarget.getBoundingClientRect();const pos=(e.clientX-box.left)*760/box.width;if(pos<614)paint(start+Math.floor((pos-14)/40)*step)}}}>
      {[28,93,158,223,288,380].map(v=><path key={v} d={'M14 '+v+'H614'} stroke="#263d54"/>)}
      {Array.from({length:6},(_,i)=><g key={i}><path d={'M'+(14+120*i)+' 12v368'} stroke="#20354b"/><text x={14+120*i} y="402" textAnchor={i?'middle':'start'} fill="#cfdeee" fontSize="15">{clock(start+i*3*step)}</text></g>)}
      {candles.map(b=>{
        const c=b.close>=b.open?'#23ddb0':'#ff667e',cx=x(b.time)
        return <g key={b.time} fill={c} tabIndex={0} role="button" aria-label={clock(b.time)+' '+usd(b.close)} onFocus={()=>paint(b.time)} onClick={()=>paint(b.time)} onKeyDown={e=>{if(e.key==='Enter')paint(b.time)}}>
        <rect x={cx-19} width="38" height="380" fill={pick===b?'#1a405a':'transparent'}/>
        <path stroke={c} strokeWidth="2" d={'M'+cx+' '+y(b.high)+'V'+y(b.low)}/>
        <rect x={cx-10} y={y(Math.max(b.open,b.close))} width="20" height={Math.max(2,Math.abs(y(b.open)-y(b.close)))}/>
        <rect x={cx-10} y={380-55*(b.volume||0)/maxVolume} width="20" height={55*(b.volume||0)/maxVolume} opacity=".65"/></g>
      })}
      {lines.map(([name,p,c],i)=><g key={name} onClick={()=>select(name)} style={{cursor:'pointer'}}>
        <path d={'M14 '+y(p)+'H603L620 '+tags[i]} stroke={c} strokeWidth={c===azure||c===violet?2:1} strokeOpacity={c===violet&&expired ? .55 : 1} strokeDasharray={c===azure?'10 3':c===violet?'3 3':'5 4'} fill="none" pointerEvents="none"/>
        <rect x="618" y={tags[i]-15} width="142" height="30" rx="5" fill={c}/>
        <text x="689" y={tags[i]-3} textAnchor="middle" fontSize="12" fontWeight="700">{name}</text><text x="689" y={tags[i]+11} textAnchor="middle" fontWeight="700" fontSize="14">{usd(p)}</text></g>)}
    </svg></div>
    <small aria-live="polite">{pick?<>{full(pick.time)} → {clock(pick.time+step)} · Apertura {usd(pick.open)} · Máx. {usd(pick.high)} · Mín. {usd(pick.low)} · {pick.time+step>now?'Parcial':'Cierre'} {usd(pick.close)} · Volumen {pick.volume?.toFixed(4)} BTC · Desde apertura V13 {delta(pick.close,ref)}</>:'Toca una vela para ver su hora, precios y volumen.'}</small>
    <div>{lines.map(([name,p,c])=><button key={name} style={{color:c}} onClick={()=>select(name)}>{name} {usd(p)}</button>)}</div>
    {active&&<p>{active[0]} · Distancia del BTC {delta(price,active[1])} · {active[2]===violet?clock(forecast?.start)+' → '+clock(forecast?.end)+' · '+windowLabel:clock(t)+' → '+clock(t+900)}</p>}
    </section>
    <aside>
    {tile('BTC/USD · Coinbase',<>{usd(price)} <small>USD · vs. Kalshi {delta(price,strike)}</small><small>{route} · {precision(eventAt)} · {best?Math.max(0,Math.round(Date.now()-best.ts*1000))+' ms aprox.':'hora de lectura'}</small></>,<>Edad estimada según el reloj del dispositivo · {precision(eventAt)} · Desde apertura {delta(price,ref)} {diff!=null&&ref?pct(diff/ref):''}</>)}
    {tile('SEÑAL V13 · '+clock(t+180),label+(current?.signal!=null?' · '+current.status:''),current?<Details r={current}/>:<>Corte fijo al minuto 3</>,current?.signal==null?'#ffdb84':current.signal?'#44efc0':'#ff788e')}
    {tile('Objetivo Kalshi',strike?<>{usd(strike)}<small>Confirmado · {precision(!confirmed?opening.dataUpdatedAt/1000:live?.kalshi_target?.ticker===target?.ticker?live?.kalshi_target?.confirmed_at:live?.market_observed_at??undefined)}</small></>:'Esperando confirmación',target?.ticker??'Sin objetivo confirmado para estos 15 minutos','#ffce61')}
    {tile('Precio al corte · '+clock(t+180),usd(current?.price),<>Confianza {pct(confidence)} · {current?.reason??label}</>)}
    {tile('Apertura · '+clock(t),usd(ref),<>Cierre {full(t+900)} · Coinbase</>)}
    {tile('COINCIDENCIA · '+agreement,<>{pct(overlap)}<small>{range?'Mismo cierre':expired?'Rango vencido':forecast?'Cierres distintos · solo visual':'Sin rango oficial'}</small></>,
      <>Intersección dividida por la unión de los intervalos de precio. Alta desde 70 %, media desde 30 %. No mide la probabilidad de acierto.</>,
      overlap==null?'#b6c9e5':overlap>=.7?'#44efc0':overlap>=.3?'#ffdb84':'#ff788e')}
    </aside></div>
    <div className="duo">
    {tile('BTC FORECASTER · 90 % · '+windowLabel,
      <><span style={{fontSize:'clamp(16px,1.7vw,24px)'}}>{forecast?usd(forecast.low)+' – '+usd(forecast.high):'Esperando'}</span>
      <small>BTC − mín. {delta(price,forecast?.low)} · BTC − máx. {delta(price,forecast?.high)}</small>
      <small>Emisión {clock(forecast?.start)} · Vence {clock(forecast?.end)} · Próxima estimada {forecast?.start&&forecast.start+300>now?mm(Math.ceil(forecast.start+300-now)):'Pendiente'}</small></>,
      <>Última lectura {full(forecast?.received)} · {forecast?'Amplitud '+usd(forecast.high!-forecast.low!):'Sin datos'} · {s?.external?.range?.error??'Referencia externa sin voto'}</>,violet)}
    {tile('V13 DINÁMICO · 90 % · 1 s',
      <><span style={{fontSize:'clamp(16px,1.7vw,24px)'}}>{band?usd(band.low)+' – '+usd(band.high):'Esperando datos recientes'}</span>
      <small>BTC − mín. {delta(price,band?.low)} · BTC − máx. {delta(price,band?.high)}</small>
      <small>Cálculo {clock(band?.updated)} · Cierre {clock(t+900)} · {mm(Math.ceil(t+900-now))} restantes</small></>,
      <>{band?.venues??'—'}/6 bolsas · {band?.samples??'—'} retornos de un segundo · Precio de {clock(band?.priceAt)}. Mínimo 60 retornos y 3 bolsas. Intervalo experimental sin calibrar de 10 000 simulaciones con volatilidad, Hawkes, flujo y libro. Sin voto.</>,azure)}
    </div>
    <details><summary>Cobertura al cierre · {s?.coverage?.n??0} comparaciones comunes</summary>
      <p>Primera pareja simultánea por contrato con igual vencimiento en el historial reciente. Cierres Coinbase dentro del rango · BTC Forecaster {s?.coverage?.purple??0}/{s?.coverage?.n??0} · V13 dinámico {s?.coverage?.blue??0}/{s?.coverage?.n??0}. Sin muestra si el total es cero.</p>
    </details>
    <section><h4>Mejores horarios · Chicago</h4><small>V13 · Mínimo 4 cierres · Orden por límite inferior de Wilson al 95 % · Aciertos / señales</small>
    <div className="grid13">{top.length?top.map(hourCard):'Aún no hay horas con 4 señales evaluadas.'}</div>
    <details><summary>Ver 24 horas · Comparar con PRO 3 y V12</summary><div className="grid13">{hours.map(hourCard)}</div></details></section>
    <section><div className="grid13">
    {tile('Bolsas', (ok?s.venues:'—')+'/6',Object.entries(market?.live??{}).map(([k,v])=><p key={k}>{k} {v.ok?'✓':'—'}</p>))}
    {tile('Motores · '+votes.length+'/9',votes.length?up+' SUBE · '+(votes.length-up)+' BAJA':'Sin votos',current?<Details r={current}/>:label)}
    {tile('Aprendizaje',(s?.n??'—')+'/120 cortes',<>{s?.source} · {s?.proCount??'—'} compatibles PRO 3<progress max={120} value={s?.n??0}/></>)}</div>
      <details><summary>Bolsas {ok?s.venues:'—'}/6　 Motores {votes.length||'—'}/9　 A favor {votes.length&&current?.signal!=null?votes.filter(p=>Number(p>=.5)===current.signal).length+'/'+votes.length:'—'}</summary>
        {market&&<p>{Object.entries(market.live).map(([k,v])=>k+(v.ok?' ✓':' —')).join(' · ')}</p>}
        {current?<Details r={current}/>:<p>Los votos se fijan al minuto 3.</p>}
      </details>
      <h4>Flujo, liquidez y derivados · {clock(chart?.updated)}</h4>
      {market?<div className="grid13">
      {tile('CVD',market.cvd?.toFixed(3)+' BTC','Diferencia acumulada entre compras y ventas agresivas.')}
      {tile('Libro',market.book?.toFixed(3),'Desequilibrio de órdenes pendientes.')}
      {tile('Grandes operaciones',market.big?.toFixed(3)+' BTC','Volumen neto de operaciones grandes.')}
      {tile('Liquidaciones',market.liq?.toFixed(3)+' BTC','Liquidaciones netas en BTC.')}
      {tile('Interés abierto',market.oi==null?'—':market.oi.toLocaleString('en-US')+' BTC','Bybit · Posiciones abiertas.')}
      {tile('Financiación',market.rate==null?'—':(100*market.rate).toFixed(5)+'%','Tasa de financiación de Bybit.')}
      </div>:<p>Esperando lecturas recientes</p>}
      {market&&<details><summary>Flujo, liquidez y derivados</summary><p>CVD {market.cvd?.toFixed(3)} BTC · Libro {market.book?.toFixed(3)} · Grandes operaciones {market.big?.toFixed(3)} BTC · Liquidaciones {market.liq?.toFixed(3)} BTC</p>
        <p>Bybit · Interés abierto {market.oi??'—'} · Financiación {market.rate==null?'—':(100*market.rate).toFixed(5)+'%'}</p>
        <p>Liquidez por zona · {market.heat?.join(' / ')}</p></details>}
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
      <details open><summary>BTC Forecaster　{forecast?usd(forecast.low)+' – '+usd(forecast.high)+' · '+windowLabel:unavailable(ext?.range)} {range?.error?'· Última válida':''}</summary>
        <p>Rango estimado del 90 % · El violeta sigue visible con su propio vencimiento. No indica dirección.</p>{info(forecast)}</details>
      <details open><summary>TerryCalls　{!terry?unavailable(ext?.terry):terry.signal==null?'Sin señal':(terry.signal?'↗ SUBE ':'↘ BAJA ')+pct(terry.chance)} {terry?.error?'· Última válida':''}</summary>
        <p>Polymarket · Confianza al emitir la señal {terry?.at?full(terry.at):'—'}. Puede usar otra referencia de cierre.</p>{info(ext?.terry)}</details>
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
    {s&&<section><h4>Historial V13 · Chicago · USD</h4><small>{s.hits}/{s.total} aciertos acumulados · Hora del corte</small>
      {hist.slice(0,3).map(r=><details key={r.t}><summary><span className="row13"><span>Corte {full(r.t+180)}</span><span>Cierre {clock(r.t+900)}</span><b>{direction(r)}</b><span>Al corte {usd(r.price)}</span><span>Final {usd(r.final)}</span></span>　{r.signal==null?'':r.status+' · '+(r.y==null?'Pendiente':r.signal===r.y?'Acierto':'Fallo')}</summary><Details r={r}/></details>)}
      <details><summary>Ver últimos {hist.length} cortes</summary>{hist.map(r=><details key={r.t}><summary>{full(r.t+180)} · {direction(r)} · {r.signal==null?'Sin voto':r.y==null?'Pendiente':r.signal===r.y?'Acierto':'Fallo'}</summary><Details r={r}/></details>)}</details>
      <details><summary>Aprendizaje · {s.source??'Preparando'} · {s.n??'—'}/120 propios</summary><p>Observación {mm(s.observed)} · PRO 3 {s.proCount??'—'} compatibles. Media desde 65 %, fuerte desde 80 %, excepcional desde 90 %. Puede abstenerse.</p></details>
      <details open><summary>Comparación · PRO 3 y V12 · resultados por hora</summary>
        {Object.entries(s.pairs).map(([k,[n,a,b]])=><p key={k}>{k==='pro'?'PRO 3 · 70/20/10':'V12 · 02:49'} · {n} cierres comunes · V13 {a} aciertos · referencia {b}</p>)}
        <div style={flex}>{Object.entries(s.hours).map(([h,[a,n]])=><span key={h}>{h} h · {a}/{n} · {pct(a/n)}</span>)}</div>
        <p>Simulación BTC · {s.trades} entradas · {s.trades?usd(s.pnl):'—'} acumulados. Exposición de 100 USD por señal, larga o corta hasta el cierre, con una operación de mercado observada en los 5 s posteriores. Sin comisiones ni deslizamiento. No representa resultados de Kalshi.</p>
      </details>
    </section>}<footer>Análisis experimental · Sin órdenes</footer></div></main>
}
