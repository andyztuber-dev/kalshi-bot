import CoinbaseSpotQuote from './CoinbaseSpotQuote'
import { HybridRecovery } from './CoinbaseRecovery'
import { useState, useEffect } from 'react'
import { useQuery } from '@tanstack/react-query'
import { fetchBtcCandles, fetchLiveFeed, fetchForwardAudit, BTC_STREAM_URL, type LiveFeed, fetchBtcHistory, fetchKalshiCandles, fetchHybridPrediction, fetchPredictionHistory, fetchResearchReport, fetchNeuralReport, fetchDirectionReport, fetchDirectionAudit, type HybridPrediction, type BtcInterval, type BtcLookback } from '../api'

import { BtcCandlestickChart } from './BtcCandlestickChart'
import { BtcProbabilityChart } from './BtcProbabilityChart'

const POLL_MS = 15000 // heavy historical charts; lightweight live feed refreshes every second

function usd(n: number | null | undefined, decimals = 2) {
  if (n === null || n === undefined) return '—'
  return `$${n.toLocaleString(undefined, { minimumFractionDigits: decimals, maximumFractionDigits: decimals })}`
}

function timeRemaining(closeTimeIso?: string): string {
  if (!closeTimeIso) return '—'
  const secs = Math.max(0, (new Date(closeTimeIso).getTime() - Date.now()) / 1000)
  const m = Math.floor(secs / 60)
  const s = Math.floor(secs % 60)
  return `${m}:${s.toString().padStart(2, '0')}`
}

// ── toolbar button ───────────────────────────────────────────────────────────

function ToolbarButton({ active, onClick, children }: { active: boolean; onClick: () => void; children: React.ReactNode }) {
  return (
    <button
      onClick={onClick}
      className={`px-2 py-1 text-[11px] font-medium rounded transition-colors ${
        active
          ? 'bg-[#2962ff] text-white'
          : 'text-[#787b86] hover:bg-[#f0f3fa] hover:text-neutral-100'
      }`}
    >
      {children}
    </button>
  )
}

// ── header ────────────────────────────────────────────────────────────────────

function KalshiTargetClock({data,isError}:{data?:LiveFeed;isError:boolean}) {
  const [now,setNow]=useState(Date.now())
  useEffect(()=>{const id=window.setInterval(()=>setNow(Date.now()),250);return()=>window.clearInterval(id)},[])
  const market=data?.market
  const valid=!!market&&!isError&&!!data?.market_fresh&&now/1000-(data?.market_observed_at??0)<=15&&Date.parse(market.close_time)>now
  return <section style={{padding:14,borderTop:'1px solid #344359',textAlign:'center',fontVariantNumeric:'tabular-nums'}}>
    <div style={{fontSize:12,fontWeight:700,color:'#f5b942'}}>PRECIO OBJETIVO KALSHI</div>
    <div style={{fontSize:'clamp(24px,3vw,42px)',fontWeight:800,color:'#f5b942',lineHeight:1.25}}>{valid&&market?usd(market.floor_strike):'—'}</div>
    <div style={{fontSize:12,fontWeight:700,marginTop:10}}>TIEMPO PARA EL CIERRE</div>
    <div style={{fontSize:48,fontWeight:800,lineHeight:1.1,color:valid&&market&&Date.parse(market.close_time)-now<=60000?'#f05263':'#f8fafc'}}>{valid&&market?timeRemaining(market.close_time):'—'}</div>
    {!valid&&<small>Esperando contrato actualizado</small>}
  </section>
}

function MarketHeader({ data, isError, transport }: { data?: LiveFeed; isError: boolean; transport: string }) {
  const [now, setNow] = useState(Date.now())
  useEffect(() => { const id = window.setInterval(() => setNow(Date.now()), 250); return () => window.clearInterval(id) }, [])
  const market = data?.market

  if (!market) {
    return (
      <div className="shrink-0 border-b border-neutral-800 bg-neutral-950 px-4 py-2 text-[11px] text-[#787b86]">
        Sin mercado actualizado · esperando datos de Kalshi
      </div>
    )
  }

  const age = Math.max(0, now / 1000 - (data?.market_observed_at ?? 0))
  const stale = isError || !data?.market_fresh || age > 15 || Date.parse(market.close_time) <= now
  const spotFresh = !isError && data?.spot_fresh && now/1000-(data.spot_trade_at??0)<=12
  const price = spotFresh ? data?.spot : null
  const priceTime = spotFresh ? data?.spot_trade_at : null
  const quote = (n: number) => Number.isFinite(n) ? (n * 100).toFixed(1) + '¢' : '—'
  return (
    <section className="shrink-0 bg-neutral-950 p-4 border-b border-neutral-800 space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div><div className="text-xs text-neutral-400">BITCOIN / USD · Coinbase</div><div className="text-3xl md:text-5xl font-bold tabular-nums">{usd(price)}</div><div className="text-xs text-neutral-400">{priceTime ? 'Última operación: ' + new Date(priceTime * 1000).toLocaleTimeString() : 'Sin precio disponible'}</div></div>
        <div className="text-right"><div className="text-xs text-neutral-400">CIERRE DEL MERCADO</div><div className="text-3xl md:text-5xl font-bold tabular-nums">{timeRemaining(market.close_time)}</div><div className="text-xs text-neutral-400">Objetivo: {usd(market.floor_strike)}</div></div>
      </div>
      <div className="grid grid-cols-2 gap-3">
        <div className="rounded-xl border border-green-900 bg-green-950/30 p-3"><div className="text-green-400 font-semibold">YES · Precio de compra</div><div className="text-3xl text-green-400 font-bold tabular-nums">{stale ? '—' : quote(market.yes_ask)}</div><div className="text-xs text-neutral-400">Bid: {stale ? '—' : quote(market.yes_bid)}</div></div>
        <div className="rounded-xl border border-red-900 bg-red-950/30 p-3"><div className="text-red-400 font-semibold">NO · Precio de compra</div><div className="text-3xl text-red-400 font-bold tabular-nums">{stale ? '—' : quote(market.no_ask)}</div><div className="text-xs text-neutral-400">Bid: {stale ? '—' : quote(market.no_bid)}</div></div>
      </div>
      <div className="flex flex-wrap gap-3 text-xs text-neutral-400"><span className={stale ? 'text-red-400' : 'text-green-400'}>{stale ? 'Datos desactualizados' : 'Cotización recibida'} · {age.toFixed(1)} s</span><span>{market.ticker}</span><span>Kalshi: {data?.market_source==='websocket'?'stream':'REST'} · Coinbase: {data?.spot_source==='websocket'?'stream':'REST'} · Pantalla: {transport}</span></div>
      <div className="text-xs text-neutral-400">Antigüedad de operación BTC: {spotFresh && priceTime ? Math.max(0,Math.round(now-priceTime*1000))+' ms' : '—'} · Antigüedad de evento Kalshi: {data?.market_event_at && !stale ? Math.max(0,Math.round(now-data.market_event_at*1000))+' ms' : 'no disponible por REST'}</div>
      <div className="text-xs text-neutral-500">Los milisegundos indican antigüedad de los eventos (sujeta al reloj del dispositivo), no velocidad de cálculo. Simulación · Kalshi liquida con BRTI.</div>
    </section>
  )
}

// ── chart panel wrapper ───────────────────────────────────────────────────────

function ChartPanel({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <div className="h-full flex flex-col min-h-0">
      <div className="border-b border-neutral-800 px-3 py-1 shrink-0 bg-neutral-950">
        <span className="text-[10px] text-[#787b86] font-medium uppercase tracking-wide">{title}</span>
      </div>
      <div className="flex-1 min-h-0">{children}</div>
    </div>
  )
}

// ── main panel ────────────────────────────────────────────────────────────────

const INTERVALS: { key: BtcInterval; label: string }[] = [
  { key: '1m', label: '1m' }, { key: '5m', label: '5m' }, { key: '15m', label: '15m' },
  { key: '1h', label: '1H' }, { key: '6h', label: '6H' }, { key: '1d', label: '1D' },
]
const LOOKBACKS: { key: BtcLookback; label: string }[] = [
  { key: '1d', label: '1D' }, { key: '3d', label: '3D' }, { key: '1w', label: '1W' }, { key: '1m', label: '1M' },
]


function ResearchProjection({ ticker, closeTime }: { ticker?: string; closeTime?: string }) {
  const { data, isError } = useQuery({
    queryKey: ['btc-candles', '1m', '1d'],
    queryFn: () => fetchBtcCandles('1m', '1d'),
    refetchInterval: POLL_MS,
  })
  return <section className="shrink-0 p-4 border-b border-neutral-800 bg-neutral-950 space-y-3">
            {(() => {
      const candles = (data ?? []).filter(c =>
        c.time + 60 <= Date.now()/1000 &&
        Number.isFinite(c.close) && c.close > 0
      ).sort((a,b) => a.time-b.time)

      const now = Date.now()
const end = Date.parse(closeTime ?? '')
if (!ticker || !Number.isFinite(end) || end <= now) {
  return <div>Esperando nuevo contrato de Kalshi...</div>
}
const slot = end - 900000
const key = 'btc-research-v3-' + ticker
      const prices = candles.map(c => c.close)

      if (prices.length < 60 || isError ||
          now/1000-candles[candles.length-1].time > 180) {
        return <div className="text-yellow-400">
          Esperando datos suficientes...
        </div>
      }

      const ema = (period: number) => {
        const k = 2/(period+1)
        return prices.reduce((a,b) => b*k+a*(1-k))
      }

      const price = prices[prices.length-1]
      const recent = prices.slice(-15)
      const changes = recent.slice(1).map((p,i) =>
        p-recent[i]
      )
      const gain = changes.reduce((s,v) =>
        s+Math.max(v,0),0)
      const loss = changes.reduce((s,v) =>
        s+Math.max(-v,0),0)
      const rsi = gain+loss > 0 ?
        100*gain/(gain+loss) : 50

      const momentum =
        (price/prices[prices.length-16]-1)*100

      const trend =
        (ema(12)/ema(26)-1)*100

      const volatility = changes.reduce((s,v) =>
        s+Math.abs(v),0)/changes.length

      const last15 = candles.slice(-15)
      const volume = last15.reduce((s,c) =>
        s+Math.max(0,c.volume),0)

      const vwap = volume > 0 ?
        last15.reduce((s,c) =>
          s+c.close*Math.max(0,c.volume),0)/volume
        : price

      const scale = Math.max(
        volatility/price*100,0.001
      )

      const score =
        0.35*Math.tanh(momentum/(scale*5)) +
        0.30*Math.tanh(trend/(scale*3)) +
        0.20*(rsi-50)/50 +
        0.15*Math.tanh(
          (price/vwap-1)*100/scale
        )

      let result = {
        slot,
        end,
        price,
        score: Math.round(50+50*score)
      }

      let saved = false

      try {
        const previous = JSON.parse(
          localStorage.getItem(key) || 'null'
        )
        if (previous && previous.slot === slot &&
            Number.isFinite(previous.score)) {
          result = previous
        } else {
          localStorage.setItem(
            key,JSON.stringify(result)
          )
        }
        saved = true
      } catch {}

      return <div className="space-y-3">
        <div className="text-xl font-bold text-yellow-400">
          MODELO EXPERIMENTAL · 15 MIN
        </div>
        <div className="grid grid-cols-2 gap-2">
          <div className="p-3 rounded-xl bg-green-950/40 text-green-400">
            Índice alcista
            <strong className="block text-3xl">
              {result.score}/100
            </strong>
          </div>
          <div className="p-3 rounded-xl bg-red-950/40 text-red-400">
            Índice bajista
            <strong className="block text-3xl">
              {100-result.score}/100
            </strong>
          </div>
        </div>
        <div className="text-xs text-neutral-400">
          Precio de referencia: {usd(result.price)}
        </div>
        <div className="text-xs text-neutral-400">
          Fin del intervalo: {new Date(result.end).toLocaleTimeString()}
        </div>
        <div className="text-xs text-neutral-400">
          {saved ? 'Resultado guardado durante el intervalo.' :
          'Almacenamiento no disponible.'}
          {' '}Índice técnico experimental, no probabilidad de acierto.
        </div>
      </div>
    })()}
  </section>
}

function HybridChart({target}: {target?: number}) {
  const {data,isError}=useQuery({queryKey:['btc-candles','1m','1d'],queryFn:()=>fetchBtcCandles('1m','1d'),refetchInterval:POLL_MS})
  const h = (data ?? []).filter(c => Number.isFinite(c.close) && c.close > 0).slice(-31)
  const last = h[h.length-1]
  const returns = h.slice(1).map((c,i)=>Math.log(c.close/h[i].close))
  const mean = returns.reduce((a,b)=>a+b,0)/Math.max(1,returns.length)
  const sigma = Math.sqrt(returns.reduce((a,b)=>a+(b-mean)**2,0)/Math.max(1,returns.length-1))
  const valid = !isError && !!last && returns.length>=20 && sigma>0 && Date.now()/1000-last.time<120 && h.slice(1).every((c,i)=>c.time-h[i].time===60)
  const spot = last?.close ?? 0
  const band = Array.from({length:16},(_,i)=>({lo:spot*Math.exp(-1.645*sigma*Math.sqrt(i)-sigma*sigma*i/2),hi:spot*Math.exp(1.645*sigma*Math.sqrt(i)-sigma*sigma*i/2)}))
  const values = [...h.map(c=>c.close),...(valid?band.flatMap(b=>[b.lo,b.hi]):[]),...(target && Number.isFinite(target)?[target]:[])]
  const low=Math.min(...values), high=Math.max(...values)
  const y=(p:number)=>170-150*(p-low)/Math.max(high-low,1)

  return <div className="mt-3">
    <div className="text-xs text-neutral-400">Historial BTC y banda de volatilidad independiente del modelo híbrido</div>
    {h.length>1 && <svg viewBox="0 0 410 205" className="w-full max-h-80" role="img" aria-label="Historial BTC y escenarios estadísticos">
      {[20,70,120,170].map(v=><line key={v} x1="0" x2="350" y1={v} y2={v} stroke="#30343b" strokeDasharray="3 4"/>)}
      {valid && <polygon points={[...band.map((b,i)=>[200+i*10,y(b.hi)].join(',')),...band.map((b,i)=>[200+i*10,y(b.lo)].join(',')).reverse()].join(' ')} fill="#34d399" opacity=".15"/>}
      <polyline points={h.map((c,i)=>[200*i/(h.length-1),y(c.close)].join(',')).join(' ')} stroke="#34d399" strokeWidth="2" fill="none"/>
      {valid && <><polyline points={band.map((b,i)=>[200+i*10,y(b.hi)].join(',')).join(' ')} stroke="#34d399" strokeDasharray="4 4" fill="none"/><polyline points={band.map((b,i)=>[200+i*10,y(b.lo)].join(',')).join(' ')} stroke="#fb7185" strokeDasharray="4 4" fill="none"/></>}
      {target && Number.isFinite(target)?<line x1="0" x2="350" y1={y(target)} y2={y(target)} stroke="#eab308" strokeDasharray="4 4"/>:null}
      <line x1="200" x2="200" y1="10" y2="180" stroke="#777" strokeDasharray="3 3"/>
      <g fill="#aaa" fontSize="10"><text x="0" y="198">Historial</text><text x="185" y="198">Ahora</text><text x="320" y="198">+15m</text>{[low,(low+high)/2,high].map((p,i)=><text key={i} x="354" y={y(p)+3}>{p.toFixed(0)}</text>)}</g>
    </svg>}
    <p className="text-xs text-neutral-400">{valid?'Banda teórica del 90% bajo volatilidad constante; cobertura no comprobada.':'Sin estimación: datos insuficientes o desactualizados.'} Amarillo: objetivo Kalshi.</p>

  </div>
}

function HybridHistory({source}: {source: 'kalshi' | 'coinbase'}) {
  const {data,isError}=useQuery({queryKey:['hybrid-history',source],queryFn:()=>fetchPredictionHistory(source),refetchInterval:60000})
  const kalshi=source==='kalshi'
  if(isError||!data)return <div className="text-xs text-neutral-400">Historial {kalshi?'Kalshi':'Coinbase'}: {isError?'no disponible':'cargando...'}</div>
  const settled=data.correct+data.incorrect
  return <div className="mt-3 text-sm space-y-2 border-t border-neutral-800 pt-3">
    <div className="font-bold">Resultados registrados · {kalshi?'Kalshi (liquidación oficial)':'Coinbase (dirección BTC 15 min)'}</div>
    <div>Total: {data.total} · Aciertos: {data.correct} · Errores: {data.incorrect} · Pendientes: {data.pending}{!!data.no_close && ' · Sin cierre confirmado '+data.no_close}</div>
    <div>Precisión en vivo: {settled?(100*data.correct/settled).toFixed(2)+'% ('+settled+' resueltos)':'Sin resultados'}</div>
    <div className="max-h-64 overflow-auto">{data.history.map(r=><div key={r.ticker} className="border-t border-neutral-800 py-2 text-xs">{new Date(r.due*1000).toLocaleString()} · {kalshi?r.ticker+' · '+(r.response.method==='market_reference'?'Mercado · ':'Híbrido · '):''}{r.response.prediction.up>=50?(kalshi?'YES':'Alcista'):(kalshi?'NO':'Bajista')} · {kalshi?'Resultado oficial: '+(r.official_result?.toUpperCase()??'pendiente'):usd(r.response.reference_price)+' → '+usd(r.final_price)} · {r.outcome==='correct'?'Acierto':r.outcome==='incorrect'?'Error':r.outcome==='no_close'?'Sin cierre confirmado':'Pendiente'}</div>)}</div>
  </div>
}

const hybridStatus: Record<string,string> = {
  not_started:'Preparando entrenamiento', downloading:'Descargando contratos históricos de Kalshi',
  training:'Entrenando los tres modelos', ready:'Modelo listo; esperando contrato',
  training_error:'Entrenamiento no disponible; reintento automático',
  waiting_first_candle:'Esperando el cierre del primer minuto del contrato',
  waiting_next_contract:'Esperando el próximo contrato para emitir un pronóstico a tiempo',
  waiting_features:'Datos del primer minuto insuficientes', waiting_market:'Esperando contrato vigente',
  waiting_retry:'Esperando siguiente actualización', rate_limited:'Límite de solicitudes; reintentando',
  waiting_history:'Historial insuficiente', waiting_data:'Datos insuficientes o desactualizados',
  model_error:'Error del modelo', error:'Datos o modelo no disponibles'
}

function ValidationMetrics({model}: {model: HybridPrediction}) {
  const v=model.validation
  if(!v)return null
  return <div className="mt-3 text-sm space-y-1">
    <div>Precisión fuera de muestra: {(v.accuracy*100).toFixed(2)}% · {v.samples} observaciones</div>
    <div className="text-xs text-neutral-300">Brier: {v.brier_score.toFixed(4)} · Log loss: {v.log_loss.toFixed(4)} (menor es mejor)</div>
    {v.hybrid_accuracy !== undefined && <div className="text-xs text-neutral-300">Híbrido: {(v.hybrid_accuracy*100).toFixed(2)}% · Brier {v.hybrid_brier?.toFixed(4)}</div>}
    {v.hybrid_beats_market_on_test === false && <div className="text-xs text-yellow-400">El híbrido no superó al mercado en la prueba fuera de muestra.</div>}
    {v.market_baseline_brier !== undefined && <div className="text-xs text-neutral-300">Referencia del mercado: Brier {v.market_baseline_brier.toFixed(4)} · Aciertos {v.market_baseline_accuracy === undefined ? '—' : (100*v.market_baseline_accuracy).toFixed(2)+'%'}</div>}
    {v.train_samples !== undefined && <div className="text-xs text-neutral-400">Entrenamiento: {v.train_samples} · Validación: {v.validation_samples} · Prueba cronológica: {v.samples}</div>}
  </div>
}

function ResearchComparison() {
  const [reportVersion,setReportVersion]=useState('latest')
  const {data,isError}=useQuery({queryKey:['btc-research-report',reportVersion],queryFn:()=>fetchResearchReport(reportVersion),refetchInterval:300000,retry:false})
  const [minute,setMinute]=useState('1')
  const [variant,setVariant]=useState('kalshi_candles')
  const result=data?.variants?.[variant]?.[minute]
  return <section className="mt-4 border-t border-neutral-800 pt-3 space-y-2">
    <div className="font-bold text-sm">Comparación de modelos · investigación offline</div>
    <label className="text-xs">Informe: <select className="bg-neutral-900 border border-neutral-700 p-1 rounded" value={reportVersion} onChange={e=>{setReportVersion(e.target.value);setVariant('kalshi_candles')}}><option value="latest">Más reciente</option><option value="3">2.400 contratos · comparación previa</option><option value="2">1.393 contratos · Kalman y contexto</option><option value="1">600 contratos · estudio inicial</option></select></label>
    {isError || data?.status!=='research_only' ? <div className="text-xs text-neutral-400">Informe {isError?'no disponible':'pendiente de evaluación'}.</div>:<>
      <div className="text-xs text-neutral-400">{data.observed_contracts} contratos de {data.requested_contracts} solicitados {data.collection_status==='partial'?'(recopilación parcial)':''} · {data.generated_at ? new Date(data.generated_at).toLocaleString() : ''}</div>
      <div className="text-xs text-neutral-400">Profundidad histórica: {data.depth_available?'disponible':'no disponible en esta evaluación'} · Coinbase: {data.coinbase_context_available?'disponible':'no disponible en esta evaluación'}</div>
      <div className="flex flex-wrap gap-2 items-center text-xs">
        <label>Datos: <select className="bg-neutral-900 border border-neutral-700 p-1 rounded" value={variant} onChange={e=>setVariant(e.target.value)}>{Object.keys(data.variants??{}).map(k=><option key={k} value={k}>{({kalshi_candles:'Velas Kalshi',observed_depth:'Profundidad observada',coinbase_context:'Contexto Coinbase',combined_context:'Profundidad + Coinbase',adaptive_context:'Kalman + régimen de volatilidad'} as Record<string,string>)[k]??k}</option>)}</select></label>
        {['1','5','10'].map(m=><button key={m} className={'px-2 py-1 border rounded '+(minute===m?'border-green-400':'border-neutral-700')} onClick={()=>setMinute(m)}>Minuto {m}</button>)}
      </div>
      {result?.status==='evaluated' && result.test_metrics ? <>
        <div className="text-xs text-neutral-300">Seleccionado en validación: {result.selected_on_validation} · Prueba: {result.test} · {result.selected_beats_market_test?'Superó la referencia en Brier en esta prueba':'No superó la referencia en Brier'}</div>
        <div className="overflow-x-auto">
          <table className="text-xs w-full text-left whitespace-nowrap">
            <thead className="text-neutral-400"><tr><th className="pr-3">Modelo</th><th className="pr-3">Aciertos</th><th className="pr-3">Brier ↓</th><th className="pr-3">Sim. neta</th><th>Estrés +2¢</th></tr></thead>
            <tbody>{Object.entries(result.test_metrics).sort((a,b)=>a[1].brier-b[1].brier).map(([name,m])=><tr key={name} className="border-t border-neutral-800"><td className="py-2 pr-3">{name==='MarketReference'?'Mercado':name}</td><td>{(100*m.accuracy).toFixed(1)}%</td><td>{m.brier.toFixed(4)}</td><td>{usd(m.simulated_at_ask.net_pnl)}</td><td>{usd(m.simulated_stress_2c.net_pnl)}</td></tr>)}</tbody>
          </table>
        </div>
        <div className="text-xs text-neutral-400">Resultados retrospectivos de un contrato hipotético por observación, con costes estimados. No incluyen garantía de ejecución, ni son pronósticos vigentes o instrucciones para apostar.</div>
      </>:<div className="text-xs text-neutral-400">Muestra insuficiente para comparar con estos datos.</div>}
    </>}
  </section>
}

function NeuralComparison() {
  const {data,isError}=useQuery({queryKey:['btc-neural-report'],queryFn:fetchNeuralReport,refetchInterval:300000,retry:false})
  const [minute,setMinute]=useState('10')
  const result=data?.reports?.[minute]?.minutes?.[minute]
  return <section className="mt-4 border-t border-neutral-800 pt-3 space-y-2">
    <div className="font-bold text-sm">Redes neuronales · evaluación retrospectiva</div>
    {data?.status==='research_only' ? <>
      <div className="text-xs text-neutral-400">{data.contracts} contratos originales · velas cerradas · sin activación del modelo en vivo</div>
      <div className="flex gap-2">{['5','10'].map(m=><button key={m} className={'text-xs px-2 py-1 border rounded '+(minute===m?'border-green-400':'border-neutral-700')} onClick={()=>setMinute(m)}>Minuto {m}</button>)}</div>
      {result && <><div className="text-xs">Seleccionado en validación: {result.selected_on_validation==='MarketReference'?'Mercado':result.selected_on_validation}</div>
      <div className="overflow-x-auto"><table className="w-full text-xs text-left whitespace-nowrap"><thead><tr><th>Modelo</th><th>Aciertos</th><th>Brier ↓</th><th>Muestra</th><th>ROI sim. +2¢</th></tr></thead>
      <tbody>{Object.entries(result.test).map(([name,m])=><tr className="border-t border-neutral-800" key={name}><td className="py-2">{name==='MarketReference'?'Mercado':name}</td><td>{(100*m.accuracy).toFixed(2)}%</td><td>{m.brier.toFixed(4)}</td><td>{m.samples}</td><td>{m.cost_stress.net_roi==null?'—':(100*m.cost_stress.net_roi).toFixed(2)+'%'}</td></tr>)}</tbody></table></div></>}
      <div className="text-xs text-neutral-400">DeepLOB pendiente de secuencias reales de profundidad, no se usan datos inventados. Costes estimados; no garantiza ejecución ni resultados futuros.</div>
    </>:<div className="text-xs text-neutral-400">{isError?'Informe no disponible':'Evaluación pendiente'}</div>}
  </section>
}

function DirectionEvidence() {
  const offline=useQuery({queryKey:['btc-direction-report'],queryFn:fetchDirectionReport,refetchInterval:300000,retry:false})
  const live=useQuery({queryKey:['btc-direction-audit'],queryFn:fetchDirectionAudit,refetchInterval:60000,retry:false})
  const r=offline.data,a=live.data
  const pct=(v:number|null|undefined)=>v==null?'—':(v*100).toFixed(2)+'%'
  return <section className="border-t border-neutral-800 pt-3 space-y-2 text-xs">
    <div className="font-semibold text-sm">Evidencia · horizonte completo de 15 minutos</div>
    {r?.status==='research_only'&&<>
      <div>{r.raw_candles?.toLocaleString()} velas reales · {r.test} ventanas de prueba sin solapamiento</div>
      <div className={r.test_beats_neutral?'text-neutral-300':'text-yellow-400'}>{r.test_beats_neutral?'El candidato seleccionado superó la referencia neutral en esta prueba retrospectiva.':'La validación no demuestra ventaja predictiva sobre el 50% neutral.'}</div>
      <div className="text-neutral-400">Selección previa a prueba: {r.selected_on_validation==='Neutral_50'?'Referencia neutral (sin dirección)':r.selected_on_validation}</div>
      <details><summary className="cursor-pointer">Comparar modelos históricos</summary><div className="overflow-x-auto"><table className="w-full whitespace-nowrap text-left"><thead><tr><th>Modelo</th><th>Aciertos</th><th>Brier ↓</th></tr></thead><tbody>{Object.entries(r.test_metrics??{}).map(([name,m])=><tr key={name} className="border-t border-neutral-800"><td className="py-1">{name}</td><td>{pct(m.accuracy)}</td><td>{m.brier?.toFixed(4)??'—'}</td></tr>)}</tbody></table></div></details>
    </>}
    {a?.status==='ok'?<div className="space-y-1"><div>En vivo · {a.records} pronósticos guardados · {a.pending} pendientes{!!a.no_close && " · Sin cierre confirmado "+a.no_close}</div><div>Aciertos en ventanas sin solapamiento: {pct(a.nonoverlapping.accuracy)} · {a.nonoverlapping.samples} liquidadas · Brier {a.nonoverlapping.brier?.toFixed(4)??'—'}</div>{!a.fixed&&<div className="text-neutral-400">Todas las ventanas móviles: {pct(a.rolling.accuracy)} · {a.rolling.samples} liquidadas (solapadas)</div>}{a.nonoverlapping.samples<100&&<div className="text-yellow-400">Muestra prospectiva aún insuficiente.</div>}</div>:<div className="text-neutral-400">Auditoría prospectiva pendiente.</div>}
  </section>
}

function MathSignal() {
  const {data,isError}=useQuery({queryKey:['btc-math-signal'],queryFn:async()=>{
    const r=await fetch('/api/btc/math-signal',{cache:'no-store'})
    if(!r.ok)throw new Error('Math signal unavailable')
    return await r.json() as {status:string;reference_time:number;direction?:string;signals?:Record<string,string|null>;up_votes?:number;down_votes?:number}
  },refetchInterval:5000,retry:false})
  const [now,setNow]=useState(Date.now()/1000)
  useEffect(()=>{const id=window.setInterval(()=>setNow(Date.now()/1000),1000);return()=>window.clearInterval(id)},[])
  const current=!isError&&data?.reference_time===Math.floor(now/900)*900
  const direction=current&&data?.status==='ok'?data.direction:null
  const color=(v?:string|null)=>v==='SUBE'?'#26d6a0':v==='BAJA'?'#f05263':'#eab308'
  return <section className="p-4 space-y-3 border-t border-neutral-800">
    <div className="font-bold text-white">MOTOR MATEMÁTICO · 15M</div>
    <div style={{fontSize:32,fontWeight:800,textAlign:'center',color:color(direction)}}>{direction??'Sin señal válida'}</div>
    {direction&&<div className="text-xs">Votos: {data?.up_votes} SUBE · {data?.down_votes} BAJA</div>}
    {['CVD','Microprecio','OFI','Hawkes'].map(k=><div key={k} style={{display:'flex',justifyContent:'space-between'}}><span>{k}</span><span style={{color:color(current?data?.signals?.[k]:null)}}>{current?data?.signals?.[k]??'Sin datos':'Sin datos'}</span></div>)}
    <div className="text-xs text-neutral-400">Votación experimental independiente, fija por período. No es una probabilidad calibrada.</div>
  </section>
}

function CoinbaseHybrid() {
  const {data,isError}=useQuery({queryKey:['coinbase-hybrid'],queryFn:()=>fetchHybridPrediction('coinbase'),refetchInterval:5000,retry:false})
  const [now,setNow]=useState(Date.now()/1000)
  useEffect(()=>{const id=window.setInterval(()=>setNow(Date.now()/1000),1000);return()=>window.clearInterval(id)},[])
  const start=Math.floor(now/900)*900
  const current=!isError&&data?.status==='ok'&&data.prediction&&data.reference_time===start&&data.due===start+900
  const up=(data?.prediction?.up??0)>=50
  return <section className="p-4 space-y-3">
    <div className="font-bold text-white">BTC · PREDICCIÓN FIJA 15M</div>
    <div className="text-sm">{new Date(start*1000).toLocaleTimeString()} — {new Date((start+900)*1000).toLocaleTimeString()}</div>
    {current ? <div style={{fontSize:42,fontWeight:800,textAlign:'center',padding:20,color:up?'#26d6a0':'#f05263'}}>{up?'↑ SUBE':'↓ BAJA'}</div> : <><div className="text-yellow-400">Sin predicción vigente para este intervalo</div><HybridRecovery/></>}
    <div className="text-xs text-neutral-400">Resultado fijo hasta el cierre. BTC/USD Coinbase; igualdad cuenta como baja. Solo análisis.</div>
    <details><summary>Validación histórica</summary>{data?.validation&&<ValidationMetrics model={data}/>}<DirectionEvidence /></details>
  </section>
}

function LiveForecastPanel({data, isError}: {data?: LiveFeed; isError:boolean}) {
  const [now,setNow] = useState(Date.now()/1000)
  useEffect(()=>{const id=window.setInterval(()=>setNow(Date.now()/1000),1000);return()=>window.clearInterval(id)},[])
  const base=data?.forecast
  const active=!isError && data?.spot_fresh && data.market_fresh &&
    now-(data.spot_trade_at??0)<=12 && now-(data.market_observed_at??0)<=15 &&
    (data.close??0)>now
  const forecast=active && base && base.ticker===data?.market?.ticker && now-base.generated_at<=15 ? base:null
  const learned=active && data?.learned?.ticker===data?.market?.ticker &&
    data?.learned && now-data.learned.generated_at<=25 ? data.learned:null
  const pct=(n:number)=>(100*n).toFixed(1)+'%'
  const agreement=active&&forecast?data?.agreement:null
  const audit=useQuery({queryKey:['btc-forward-audit'],queryFn:fetchForwardAudit,refetchInterval:60000,retry:false})
  const minute=data?.market?Math.min(14,Math.max(0,Math.floor((now-Date.parse(data.market.open_time)/1000)/60))):null
  const evidence=audit.data?.metrics.find(m=>m.model==='gbm'&&m.minute===minute)
  return <section className="shrink-0 border-b border-neutral-800 bg-neutral-950 p-4 space-y-3">
    <div className="font-bold text-white">PRONÓSTICO CONTINUO · CIERRE DEL CONTRATO 15M</div>
    <div className="text-xs text-neutral-400">Actualización objetivo: 1 s (modelo estadístico), 15 s (XGBoost). Estimaciones experimentales, no órdenes.</div>
    {forecast ? <>
      <div className="grid grid-cols-2 gap-3">
        <div className="rounded bg-green-950 p-3 text-green-400"><div>YES · GBM</div><div className="text-3xl font-bold">{pct(forecast.gbm_yes)}</div></div>
        <div className="rounded bg-red-950 p-3 text-red-400"><div>NO · GBM</div><div className="text-3xl font-bold">{pct(1-forecast.gbm_yes)}</div></div>
      </div>
      <div className="text-xs text-neutral-300">Referencia del mercado (punto medio): YES {pct(forecast.market_yes)} · NO {pct(1-forecast.market_yes)} · Cálculo: {Math.max(0,now-forecast.generated_at).toFixed(0)} s</div>
      <div className="text-xs text-neutral-400">GBM: distancia al strike, tiempo y volatilidad de velas cerradas. Coinbase es una aproximación del índice de liquidación.</div>
    </> : <div className="text-yellow-400">Sin estimación vigente · esperando datos recientes e historial suficiente.</div>}
    {learned ? <div className="rounded border border-neutral-700 p-3 text-sm">XGBoost calibrado experimental: YES {pct(learned.yes)} · NO {pct(1-learned.yes)} · hace {Math.max(0,now-learned.generated_at).toFixed(0)} s</div> :
    <div className="text-xs text-neutral-400">XGBoost: esperando modelo entrenado e información suficiente.</div>}
    {forecast?.brti_yes != null ? <div className="rounded border border-cyan-800 p-3 text-sm"><div className="font-semibold text-cyan-300">BRTI · modelo del promedio de liquidación</div><div>YES {pct(forecast.brti_yes)} · NO {pct(1-forecast.brti_yes)}</div><div className="text-xs text-neutral-400">Experimental, volatilidad Coinbase; aún sin calibración prospectiva.</div></div> :
    <div className="text-xs text-neutral-400">Modelo BRTI: esperando índice oficial y datos suficientes.</div>}
    <div className="rounded border border-neutral-700 p-3 space-y-1 text-xs">
      <div className="text-sm font-semibold">Calidad de la evidencia · minuto {minute??'—'}</div>
      <div className={agreement?.status==='agreement'?'text-neutral-300':'text-yellow-400'}>{!agreement || agreement.status==='unavailable'?'Datos insuficientes':agreement.status==='insufficient_models'?'Solo un modelo disponible · no se puede comparar':agreement.status==='disagreement'?'Modelos en desacuerdo · incertidumbre elevada':'Modelos coinciden · no significa certeza'}</div>
      {agreement?.spread!=null&&<div>{agreement.models} modelos · rango YES {pct(agreement.min_yes!)}–{pct(agreement.max_yes!)} · dispersión {(100*agreement.spread).toFixed(1)} puntos</div>}
      {evidence&&evidence.samples>0?<div>Acierto prospectivo GBM: {pct(evidence.accuracy)} · {evidence.samples} contratos {evidence.accuracy_interval_95?'· IC 95% '+pct(evidence.accuracy_interval_95[0])+'–'+pct(evidence.accuracy_interval_95[1]):''}</div>:<div>Precisión prospectiva: sin resultados liquidados suficientes para este minuto.</div>}
      {(!evidence||evidence.samples<100)&&<div className="text-yellow-400">Confianza estadística no establecida (menos de 100 observaciones por minuto).</div>}
      <div className="text-neutral-400">La dispersión es descriptiva y el intervalo corresponde al acierto observado, no a la probabilidad del contrato actual.</div>
      {data?.context?.kalshi_auth_configured===false&&<div className="text-yellow-400">BRTI: credenciales de lectura de Kalshi no configuradas en el servidor.</div>}
    </div>
    <div className="grid grid-cols-2 gap-2 text-xs">
      <div className="border border-neutral-800 rounded p-2">Índice BRTI: {active && data?.context?.brti && now-data.context.brti.event_at<=10 ? usd(data.context.brti.price):'Sin datos vigentes'}</div>
      <div className="border border-neutral-800 rounded p-2">Kraken BTC/USD: {active && data?.context?.kraken && now-data.context.kraken.event_at<=10? usd(data.context.kraken.mid):'Sin datos vigentes'}</div>
      <div className="border border-neutral-800 rounded p-2">Diferencia Kraken − Coinbase: {active && data?.context?.cross_exchange_spread!=null && data.context.kraken && now-data.context.kraken.event_at<=10? usd(data.context.cross_exchange_spread):'—'}</div>
      <div className="border border-neutral-800 rounded p-2">Desequilibrio de libro YES/NO ({data?.context?.book?.source==='rest'?'REST':'stream'}): {active && data?.context?.book && now-data.context.book.received_at<=15?(100*data.context.book.imbalance).toFixed(1)+'%':'Sin libro vigente'}</div>
      <div className="border border-neutral-800 rounded p-2">Régimen volatilidad: {forecast?.regime?({high:'Alta',normal:'Normal',low:'Baja'}[forecast.regime.label]??forecast.regime.label)+' · '+forecast.regime.ratio.toFixed(2)+'×':'—'}</div>
      <div className="border border-neutral-800 rounded p-2">Promedio oficial último minuto: {active && data?.context?.brti_1hz?.final_minute && now-data.context.brti_1hz.event_at<=3?usd(data.context.brti_1hz.final_minute.average)+' · '+data.context.brti_1hz.final_minute.count+'/60':'—'}</div>
    </div>
    <div className="text-xs text-yellow-400">No se ha demostrado ventaja estable frente al mercado. No garantiza resultados.</div>
  </section>
}

// Keep rapid updates isolated from the large historical chart component tree.
function StreamingLivePanels({children, advanced}: {children: React.ReactNode, advanced: boolean}) {
  const [streamAt,setStreamAt]=useState(0)
  const [stream,setStream]=useState<LiveFeed>()
  const [connected,setConnected]=useState(false)
  useEffect(()=>{
    let last=0
    let source:EventSource|undefined
    if (typeof EventSource!=='undefined') {
      source=new EventSource(BTC_STREAM_URL)
      source.onmessage=(event)=>{
        try {
          const payload=JSON.parse(event.data) as LiveFeed
          if (!Number.isFinite(payload.server_at)) return
          last=performance.now()
          setStreamAt(Date.now());setStream(payload)
          setConnected(true)
        } catch { /* invalid frame must not refresh freshness */ }
      }
      source.onerror=()=>setConnected(false)
    }
    const timeout=window.setInterval(()=>{
      if (performance.now()-last>3000) setConnected(false)
    },500)
    return ()=>{source?.close();window.clearInterval(timeout)}
  },[])
  const fallback=useQuery({
    queryKey:['btc-live-fallback'],
    queryFn:fetchLiveFeed,
    enabled:!connected,
    refetchInterval:connected?false:1000,
    retry:false,
  })
  const data=connected?stream:fallback.data
  const failed=!connected&&fallback.isError
  return <>
    {/* Keep the same live connection, chart filters and history queries across views. */}
    <div hidden={advanced} className={advanced ? undefined : 'btc-terminal-grid'}><main className="btc-terminal-chart">{children}</main><aside className="btc-terminal-side"><CoinbaseSpotQuote compact fallbackPrice={!failed&&data?.spot_fresh?data.spot:null} fallbackEventAt={data?.spot_trade_at} fallbackSource={data?.spot_source} serverAt={data?.server_at} responseAt={connected?streamAt:fallback.dataUpdatedAt}/><KalshiTargetClock data={data} isError={failed}/><CoinbaseHybrid /><MathSignal /></aside></div>
    <details hidden={!advanced} className="btc-terminal-details"><summary>Cotizaciones y cierre Kalshi</summary><MarketHeader data={data} isError={failed} transport={connected?'stream':'REST'}/></details>
    <details hidden={!advanced} className="btc-terminal-details"><summary>Contrato Kalshi y fuentes</summary><LiveForecastPanel data={data} isError={failed}/></details>
  </>
}

function ForwardAuditPanel() {
  const {data,isError}=useQuery({queryKey:['btc-forward-audit'],queryFn:fetchForwardAudit,refetchInterval:60000,retry:false})
  const [selectedMinute,setSelectedMinute]=useState(10)
  const rows=data?.metrics.filter(m=>m.minute===selectedMinute)??[]
  return <section className="p-4 border-b border-neutral-800 text-sm space-y-2">
    <div className="font-bold">VALIDACIÓN PROSPECTIVA · RESULTADOS OFICIALES</div>
    <div className="text-xs text-neutral-400">Un registro previo al cierre por minuto y contrato; sin reconstrucción posterior. Últimos 30 días.</div>
    {isError?<div className="text-yellow-400 text-xs">Auditoría no disponible</div>:<div>{data?.contracts??0} contratos · {data?.snapshots??0} registros · {data?.settled??0} registros liquidados</div>}
    <label className="text-xs">Minuto: <select className="bg-neutral-900 border border-neutral-700 rounded p-1" value={selectedMinute} onChange={e=>setSelectedMinute(Number(e.target.value))}>{Array.from({length:15},(_,i)=><option key={i} value={i}>{i}</option>)}</select></label>
    {rows.length>0?<div className="overflow-auto"><table className="w-full text-xs whitespace-nowrap"><thead><tr><th>Modelo</th><th>N</th><th>Aciertos</th><th>IC 95%</th><th>Brier ↓</th><th>Mercado pareado</th><th>ROI sim.</th><th>Estrés +2¢</th></tr></thead><tbody>{rows.map(r=><tr key={r.model+'-'+r.minute} className="border-t border-neutral-800 text-center"><td>{r.model}</td><td>{r.samples}</td><td>{(100*r.accuracy).toFixed(1)}%</td><td>{r.accuracy_interval_95?r.accuracy_interval_95.map(v=>(100*v).toFixed(1)+'%').join('–'):'—'}</td><td>{r.brier.toFixed(3)}</td><td>{r.market_accuracy_matched!=null?(100*r.market_accuracy_matched).toFixed(1)+'% ('+r.matched_market_samples+')':'—'}</td><td>{r.simulation?.net_roi!=null?(100*r.simulation.net_roi).toFixed(1)+'%':'—'}</td><td>{r.simulation?.stress_roi!=null?(100*r.simulation.stress_roi).toFixed(1)+'%':'—'}</td></tr>)}</tbody></table></div>:<div className="text-neutral-400 text-xs">Aún no hay suficientes resultados oficiales en los minutos de comparación.</div>}
    <div className="text-xs text-neutral-500">Mercado pareado compara los mismos contratos. Simulación: un contrato hipotético al ask capturado, comisiones estimadas, sin garantía de ejecución; no sumar minutos distintos. No son beneficios reales.</div>
  </section>
}

export function BtcMarketView({advanced = false}: {advanced?: boolean}) {
  const [interval, setInterval_] = useState<BtcInterval>('1m')
  const [lookback, setLookback] = useState<BtcLookback>('1d')
  const [historyRange, setHistoryRange] = useState<'1h' | '1d' | '1w' | '1m'>('1d')
  const [showPatterns, setShowPatterns] = useState(false)
  const viewKey = `${interval}-${lookback}`

  const { data: candles } = useQuery({
    queryKey: ['btc-candles', interval, lookback],
    queryFn: () => fetchBtcCandles(interval, lookback),
    refetchInterval: POLL_MS,
  })

  const { data: kalshiCandles } = useQuery({
    queryKey: ['btc-kalshi-candles', historyRange],
    queryFn: () => fetchKalshiCandles(historyRange),
    refetchInterval: POLL_MS,
  })

  const { data: snapshots } = useQuery({
    queryKey: ['btc-history', historyRange],
    queryFn: () => fetchBtcHistory(historyRange),
    refetchInterval: POLL_MS,
  })

  const { data: marketData } = useQuery({
    queryKey: ['btc-live-feed'],
    queryFn: fetchLiveFeed,
    refetchInterval: 5000,
    retry: false,
  })
  const { data: hybrid, isError: hybridError } = useQuery({
    queryKey: ['btc-hybrid'],
    queryFn: () => fetchHybridPrediction('kalshi'),
    refetchInterval: 15000,
    retry: false
  })


  return (
    <div className="btc-terminal flex-1 min-h-0 flex flex-col overflow-y-auto bg-neutral-950 text-neutral-100" style={{ fontFamily: "-apple-system, 'Trebuchet MS', Roboto, Ubuntu, sans-serif" }}>
      {advanced && <h1 className="mx-4 mt-4 mb-1 text-lg font-semibold">BTC / USD · Información avanzada</h1>}
      <StreamingLivePanels advanced={advanced}>
      <section style={{padding:12, minWidth:0}}><h2 style={{fontSize:18,fontWeight:700}}>Bitcoin / USD</h2>
      {/* toolbar: TradingView-style filter row */}
      <div className="shrink-0 border-b border-neutral-800 bg-neutral-950 px-3 py-1.5 flex items-center gap-4 flex-wrap">
        <div className="flex items-center gap-0.5 border border-neutral-800 rounded p-0.5">
          {INTERVALS.map(i => (
            <ToolbarButton key={i.key} active={interval === i.key} onClick={() => setInterval_(i.key)}>{i.label}</ToolbarButton>
          ))}
        </div>
        <div className="flex items-center gap-0.5 border border-neutral-800 rounded p-0.5">
          {LOOKBACKS.map(l => (
            <ToolbarButton
              key={l.key}
              active={lookback === l.key}
              onClick={() => { setLookback(l.key); setHistoryRange(l.key === '3d' ? '1w' : l.key) }}
            >
              {l.label}
            </ToolbarButton>
          ))}
        </div>
        <ToolbarButton active={showPatterns} onClick={() => setShowPatterns(v => !v)}>
          Pattern markers
        </ToolbarButton>
        <div className="flex-1" />
        <span className="text-[10px] text-[#9598a1]">
          Pantalla en vivo por stream · Historial: consulta 15 s · {snapshots?.length ?? 0} puntos · {kalshiCandles?.length ?? 0} velas Kalshi
        </span>
      </div>


<div style={{height:'clamp(340px, 52vh, 620px)',width:'100%'}}><BtcCandlestickChart liveBtc candles={candles ?? []} showPatterns={showPatterns} viewKey={viewKey} targetPrice={marketData?.market?.floor_strike} targetLabel="Objetivo Kalshi" /></div></section>
      </StreamingLivePanels>
      <details hidden={!advanced} className="btc-terminal-details"><summary>Indicadores, historial y validación</summary>
      <ForwardAuditPanel />
      <div className="shrink-0 border-b border-neutral-800 bg-neutral-950 p-4">
        <div className="text-sm font-bold text-white">
          EXPERIMENTO FIJO · PRIMER MINUTO
        </div>
        <div className="text-xs text-neutral-400">
          XGBoost + LightGBM + Regresion logistica
        </div>

        {!hybridError &&
         hybrid?.status === 'ok' && hybrid.prediction &&
         (hybrid.due??0)>Date.now()/1000 &&
         hybrid?.ticker === marketData?.market?.ticker ? (
          <>
            <div className="mt-3 text-xs text-neutral-300">{hybrid.method==='market_reference'?'Referencia del mercado (seleccionada en validación; no es un pronóstico IA)':'Predicción experimental del híbrido (seleccionada en validación)'}</div>
            <div className="grid grid-cols-2 gap-3 mt-3">
              <div className="rounded bg-green-950 p-3">
                <div className="text-green-400">YES</div>
                <div className="text-3xl font-bold text-green-400">
                  {hybrid.prediction.up}%
                </div>
              </div>
              <div className="rounded bg-red-950 p-3">
                <div className="text-red-400">NO</div>
                <div className="text-3xl font-bold text-red-400">
                  {hybrid.prediction.down}%
                </div>
              </div>
            </div>
            {hybrid.market_midpoint !== undefined && hybrid.method!=='market_reference' && <div className="text-xs text-neutral-400 mt-2">Referencia del mercado: YES {(hybrid.market_midpoint*100).toFixed(2)}% · NO {((1-hybrid.market_midpoint)*100).toFixed(2)}%</div>}
            {hybrid.hybrid_prediction && hybrid.method==='market_reference' && <div className="text-xs text-neutral-400 mt-2">Modelo IA experimental: YES {hybrid.hybrid_prediction.up}% · NO {hybrid.hybrid_prediction.down}%</div>}
            <ValidationMetrics model={hybrid}/>
            <div className="text-xs text-neutral-400">Contrato: {hybrid.ticker} · Cierre: {new Date((hybrid.due??0)*1000).toLocaleTimeString()} · Strike: {usd(hybrid.reference_price)}</div>
            <div className="mt-2 text-xs text-yellow-400">
              Pronóstico del primer minuto, conservado para evaluación. No es una actualización en vivo.
            </div>
          </>
        ) : (
          <div className="mt-3 text-yellow-400">
            {hybridError ? 'Modelo no disponible' :
              (hybridStatus[hybrid?.status??'']??'Esperando resultado del modelo...')}
          </div>
        )}
        <HybridChart target={marketData?.market?.floor_strike} />
        <HybridHistory source="kalshi" />
        <HybridHistory source="coinbase" />
        <ResearchComparison />
        <NeuralComparison />
        {(() => {
  const p = Array.from(
    new Map((candles ?? [])
      .filter(c => Number.isFinite(c.close) && c.close > 0)
      .map(c => [c.time, c])).values()
  ).sort((a,b) => a.time-b.time)

  if (p.length < 50) return null
  const intervalSeconds = {'1m':60,'5m':300,'15m':900,'1h':3600,'6h':21600,'1d':86400}[interval]
  if (Date.now()/1000-p[p.length-1].time > intervalSeconds+120) return <div className="text-xs text-yellow-400 mt-4">Indicadores técnicos: historial desactualizado.</div>

  const prices = p.map(c => c.close)
  const last = prices[prices.length-1]

  const ema = (n: number) =>
    prices.reduce((a,b) =>
      a + (b-a)*2/(n+1))

  const changes = prices.slice(-15)
    .slice(1).map((v,i) =>
      v-prices[prices.length-15+i])

  const gain = changes.reduce(
    (a,b) => a+Math.max(b,0),0)
  const loss = changes.reduce(
    (a,b) => a+Math.max(-b,0),0)

  const rsi = gain+loss > 0
    ? 100*gain/(gain+loss) : 50

  const macd = ema(12)-ema(26)
  const recent = p.slice(-50)
  const volume = recent.reduce(
    (a,c) => a+Math.max(0,c.volume),0)

  const vwap = volume > 0
    ? recent.reduce((a,c) =>
        a+c.close*Math.max(0,c.volume),0)/volume
    : last

  const indicators = [
    ['RSI 14', rsi.toFixed(2)],
    ['MACD', macd.toFixed(2)],
    ['EMA 9', usd(ema(9))],
    ['EMA 21', usd(ema(21))],
    ['EMA 50', usd(ema(50))],
    ['VWAP 50', usd(vwap)]
  ]

  return (
    <section className="mt-4 space-y-3">
      <div className="font-bold text-white">
        INDICADORES TECNICOS BTC
      </div>
      <div className="text-xs text-neutral-400">
        Intervalo: {interval}
      </div>
      <div className="grid grid-cols-2 md:grid-cols-3 gap-3">
        {indicators.map(([name,value]) => (
          <div key={name}
            className="rounded-xl border border-neutral-800 bg-neutral-900 p-3">
            <div className="text-xs text-neutral-400">
              {name}
            </div>
            <div className="text-xl font-bold text-white">
              {value}
            </div>
          </div>
        ))}
      </div>
    </section>
  )
})()}
      </div>


      <ResearchProjection
  ticker={marketData?.market?.ticker}
  closeTime={marketData?.market?.close_time}
/>

      </details>
      <details hidden={advanced} className="btc-terminal-details"><summary>Gráficas adicionales</summary>
      {/* 2x2 grid: all four charts share the same filters, theme, pattern markers, and view-state preservation */}
      <div className="shrink-0 grid grid-cols-1 md:grid-cols-2 auto-rows-[300px] overflow-y-auto">
        <div className="border-b border-r border-neutral-800 min-h-0">
          <ChartPanel title="BTC/USD Candlestick (Coinbase)">
            <BtcCandlestickChart liveBtc candles={candles ?? []} showPatterns={showPatterns} viewKey={viewKey} />
          </ChartPanel>
        </div>

        <div className="border-b border-neutral-800 min-h-0">
          <ChartPanel title="BTC/USD vs. Kalshi Target (Candlestick)">
            <BtcCandlestickChart liveBtc
              candles={candles ?? []}
              showPatterns={showPatterns}
              viewKey={viewKey}
              targetPrice={marketData?.market?.floor_strike}
              targetLabel="Target"
            />
          </ChartPanel>
        </div>

        <div className="border-r border-neutral-800 min-h-0">
          <ChartPanel title="Kalshi YES Price (Candlestick, real orderbook OHLC)">
            <BtcCandlestickChart
              candles={kalshiCandles ?? []}
              showPatterns={showPatterns}
              viewKey={historyRange}
              targetPrice={0.5}
              targetLabel="50%"
            />
          </ChartPanel>
        </div>

        <div className="min-h-0">
          <ChartPanel title="Kalshi YES market midpoint (not a forecast)">
            <BtcProbabilityChart snapshots={snapshots ?? []} viewKey={historyRange} />
          </ChartPanel>
        </div>
      </div>
      </details>
    </div>
  )
}
