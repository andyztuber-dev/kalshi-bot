import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { fetchBtcCandles, fetchBtcMarket, fetchBtcHistory, fetchKalshiCandles, type BtcInterval, type BtcLookback } from '../api'

import { BtcCandlestickChart } from './BtcCandlestickChart'
import { BtcProbabilityChart } from './BtcProbabilityChart'

const POLL_MS = 1000 // 1Hz, per spec: orderbook, BTC price, and candles all refresh every second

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
          : 'text-[#787b86] hover:bg-[#f0f3fa] hover:text-[#131722]'
      }`}
    >
      {children}
    </button>
  )
}

// ── header ────────────────────────────────────────────────────────────────────

function MarketHeader() {
  const { data } = useQuery({
    queryKey: ['btc-market'],
    queryFn: fetchBtcMarket,
    refetchInterval: POLL_MS,
  })
  const market = data?.market

  if (!market) {
    return (
      <div className="shrink-0 border-b border-[#e0e3eb] bg-white px-4 py-2 text-[11px] text-[#787b86]">
        No open KXBTC15M window right now
      </div>
    )
  }

  const yesMidPct = ((market.yes_bid + market.yes_ask) / 2 * 100).toFixed(1)

  return (
    <div className="shrink-0 border-b border-[#e0e3eb] bg-white px-4 py-2 flex items-center gap-5 flex-wrap">
      <div>
        <span className="text-[13px] font-semibold text-[#131722]">
          {market.title}
        </span>
        <span className="ml-2 text-[10px] text-[#787b86]">{market.ticker}</span>
      </div>
      <div className="text-[11px]">
        <span className="text-[#787b86] mr-1">Target</span>
        <span className="text-[#ff9800] font-medium tabular-nums">{usd(market.floor_strike)}</span>
      </div>
      <div className="text-[11px]">
        <span className="text-[#787b86] mr-1">YES</span>
        <span className="text-[#26a69a] font-medium tabular-nums">{yesMidPct}%</span>
        <span className="text-[#9598a1] ml-1">
          ({(market.yes_bid * 100).toFixed(0)}/{(market.yes_ask * 100).toFixed(0)}c)
        </span>
      </div>
      <div className="text-[11px]">
        <span className="text-[#787b86] mr-1">Volume</span>
        <span className="text-[#131722] tabular-nums">{market.volume.toLocaleString(undefined, { maximumFractionDigits: 0 })}</span>
      </div>
      <div className="text-[11px]">
        <span className="text-[#787b86] mr-1">Closes in</span>
        <span className="text-[#131722] tabular-nums font-semibold">{timeRemaining(market.close_time)}</span>
      </div>
      <div className="flex-1" />
      <span className="text-[10px] text-[#9598a1]">Settles on CF Benchmarks BRTI · BTC price feed below is a Coinbase spot proxy, not licensed BRTI data</span>
    </div>
  )
}

// ── chart panel wrapper ───────────────────────────────────────────────────────

function ChartPanel({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <div className="h-full flex flex-col min-h-0">
      <div className="border-b border-[#e0e3eb] px-3 py-1 shrink-0 bg-white">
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


function ExperimentalForecast() {
  const { data, isError, dataUpdatedAt } = useQuery({
    queryKey: ['btc-candles', '1m', '1d'],
    queryFn: () => fetchBtcCandles('1m', '1d'),
    refetchInterval: POLL_MS,
  })
  const now = Math.floor(Date.now()/1000)
  const rows = Array.from(new Map((data ?? []).filter(c => Number.isFinite(c.close) && c.close > 0 && Number(c.time)+60 <= now).map(c => [Number(c.time), c])).values()).sort((a,b)=>Number(a.time)-Number(b.time))
  const last = rows[rows.length-1]
  if (isError || !last || now-Number(last.time)>180 || Date.now()-dataUpdatedAt>180000 || rows.length<90) return <div className="px-3 py-2 text-xs">Proyección experimental: esperando datos recientes suficientes.</div>
  const samples: number[] = []
  for(let i=15;i<rows.length;i+=15) {
    if(Number(rows[i].time)-Number(rows[i-15].time)===900) samples.push(Math.log(rows[i].close/rows[i-15].close))
  }
  if(samples.length<20) return <div className="px-3 py-2 text-xs">Proyección experimental: historial insuficiente.</div>
  const mean=samples.reduce((a,b)=>a+b,0)/samples.length
  // Walk-forward: each prediction uses only earlier completed returns.
  let hits=0, misses=0, ties=0, running=samples.slice(0,20).reduce((a,b)=>a+b,0)
  for(let i=20;i<samples.length;i++){
    const predicted=Math.sign(running/i), actual=Math.sign(samples[i])
    if(predicted===0 || actual===0) ties++
    else if(predicted===actual) hits++
    else misses++
    running+=samples[i]
  }
  const evaluated=hits+misses
  const up=samples.filter(x=>x>0).length/samples.length
  const down=samples.filter(x=>x<0).length/samples.length
  const past=rows.slice(-30).map(c=>c.close)
  const future=Array.from({length:16},(_,i)=>last.close*Math.exp(mean*i/15))
  const values=[...past,...future]
  const lo=Math.min(...values), hi=Math.max(...values)
  const y=(v:number)=>105-90*(v-lo)/(hi-lo || 1)
  const x=(i:number)=>12+i*576/44
  const historical=past.map((v,i)=>x(i)+','+y(v)).join(' ')
  const projected=future.map((v,i)=>x(i+29)+','+y(v)).join(' ')
  const color=mean>=0?'#168578':'#d84343'
  return <div className="shrink-0 border-b border-[#e0e3eb] px-3 py-2 bg-white">
    <div className="flex flex-wrap gap-3 items-center text-xs">
      <strong>BTC · Próximos 15 minutos · Experimental</strong>
      <strong style={{color}}>{mean>0?'SUBE':mean<0?'BAJA':'ESTABLE'}</strong>
      <span>Subidas históricas: {(up*100).toFixed(1)}% · Bajadas: {(down*100).toFixed(1)}%</span>
      <span>Base: {usd(last.close)} · Proyección: {usd(future[15])}</span>
    </div>
    <div className="text-xs mt-1">Prueba histórica secuencial: {evaluated ? (100*hits/evaluated).toFixed(1)+'% aciertos' : 'sin resultados suficientes'} · {hits} aciertos · {misses} errores · {ties} empates · {evaluated} evaluaciones direccionales.</div>
    <svg viewBox="0 0 600 125" className="w-full h-28" role="img" aria-label="Historial y proyección experimental de Bitcoin">
      <line x1={x(29)} x2={x(29)} y1="5" y2="110" stroke="#9598a1" strokeDasharray="3 3"/>
      <polyline points={historical} fill="none" stroke="#2962ff" strokeWidth="2"/>
      <polyline points={projected} fill="none" stroke={color} strokeWidth="2" strokeDasharray="5 3"/>
      <text x="12" y="122" fontSize="10" fill="#787b86">Historial</text><text x={x(29)} y="122" fontSize="10" fill="#787b86">Último cierre</text><text x="550" y="122" fontSize="10" fill="#787b86">+15 min</text>
    </svg>
    <div className="text-[10px] text-[#787b86]">Modelo base: media de {samples.length} retornos históricos de 15 min no superpuestos. Frecuencias históricas, no probabilidades calibradas. Predicción no validada; no ejecuta órdenes.</div>
  </div>
}

export function BtcMarketView() {
  const [interval, setInterval_] = useState<BtcInterval>('1m')
  const [lookback, setLookback] = useState<BtcLookback>('1d')
  const [historyRange, setHistoryRange] = useState<'1h' | '1d' | '1w' | '1m'>('1d')
  const [showPatterns, setShowPatterns] = useState(true)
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
    queryKey: ['btc-market'],
    queryFn: fetchBtcMarket,
    refetchInterval: POLL_MS,
  })

  return (
    <div className="flex-1 min-h-0 flex flex-col overflow-hidden bg-white text-[#131722]" style={{ fontFamily: "-apple-system, 'Trebuchet MS', Roboto, Ubuntu, sans-serif" }}>
      <MarketHeader />
      <ExperimentalForecast />

      {(() => {
        const rows = Array.from(
          new Map((candles ?? [])
            .filter(c => Number.isFinite(c.close) && c.close > 0)
            .map(c => [c.time, c])).values()
        ).sort((a, b) => a.time - b.time)

        if (rows.length < 50) return null

        const prices = rows.map(c => c.close)
        const ema = (values: number[], n: number) => {
          const k = 2 / (n + 1)
          return values.reduce<number[]>((out, v) => {
            out.push(out.length
              ? v * k + out[out.length - 1] * (1 - k)
              : v)
            return out
          }, [])
        }

        const last = (a: number[]) => a[a.length - 1]
        const e9 = last(ema(prices, 9))
        const e21 = last(ema(prices, 21))
        const e50 = last(ema(prices, 50))
        const fast = ema(prices, 12)
        const slow = ema(prices, 26)
        const macd = fast.map((v, i) => v - slow[i])
        const signal = last(ema(macd, 9))

        const changes = prices.slice(1)
          .map((v, i) => v - prices[i])

        let gain = changes.slice(0, 14)
          .reduce((a, v) => a + Math.max(v, 0), 0) / 14
        let loss = changes.slice(0, 14)
          .reduce((a, v) => a + Math.max(-v, 0), 0) / 14

        for (const v of changes.slice(14)) {
          gain = (gain * 13 + Math.max(v, 0)) / 14
          loss = (loss * 13 + Math.max(-v, 0)) / 14
        }

        const rsi = loss === 0
          ? (gain === 0 ? 50 : 100)
          : 100 - 100 / (1 + gain / loss)

        const p20 = prices.slice(-20)
        const mean = p20.reduce((a, b) => a + b, 0) / 20
        const sd = Math.sqrt(p20.reduce(
          (a, b) => a + (b - mean) ** 2, 0) / 20)

        const volume = rows[rows.length - 1].volume

        const indicators = [
          ['RSI 14', rsi.toFixed(2)],
          ['MACD', last(macd).toFixed(2)],
          ['MACD Signal', signal.toFixed(2)],
          ['EMA 9', e9.toFixed(2)],
          ['EMA 21', e21.toFixed(2)],
          ['EMA 50', e50.toFixed(2)],
          ['Bollinger superior', (mean + 2 * sd).toFixed(2)],
          ['Bollinger inferior', (mean - 2 * sd).toFixed(2)],
          ['Volumen', volume.toFixed(2)]
        ]

        return (
          <div className="shrink-0 bg-black text-white p-3">
            <div className="text-sm font-bold mb-2">
              INDICADORES BTC · {interval}
            </div>
            <div className="grid grid-cols-3 gap-2">
              {indicators.map(([name, value]) => (
                <div key={name}
                  className="border border-neutral-700 rounded p-2">
                  <div className="text-xs text-neutral-400">
                    {name}
                  </div>
                  <div className="text-lg font-bold text-emerald-400">
                    {value}
                  </div>
                </div>
              ))}
            </div>
          </div>
        )
      })()}

      {/* toolbar: TradingView-style filter row */}
      <div className="shrink-0 border-b border-[#e0e3eb] bg-white px-3 py-1.5 flex items-center gap-4 flex-wrap">
        <div className="flex items-center gap-0.5 border border-[#e0e3eb] rounded p-0.5">
          {INTERVALS.map(i => (
            <ToolbarButton key={i.key} active={interval === i.key} onClick={() => setInterval_(i.key)}>{i.label}</ToolbarButton>
          ))}
        </div>
        <div className="flex items-center gap-0.5 border border-[#e0e3eb] rounded p-0.5">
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
          1Hz live · {snapshots?.length ?? 0} orderbook points · {kalshiCandles?.length ?? 0} Kalshi candles loaded
        </span>
      </div>

      {/* 2x2 grid: all four charts share the same filters, theme, pattern markers, and view-state preservation */}
      <div className="flex-1 min-h-0 grid grid-cols-2 grid-rows-2">
        <div className="border-b border-r border-[#e0e3eb] min-h-0">
          <ChartPanel title="BTC/USD Candlestick (Coinbase)">
            <BtcCandlestickChart candles={candles ?? []} showPatterns={showPatterns} viewKey={viewKey} />
          </ChartPanel>
        </div>

        <div className="border-b border-[#e0e3eb] min-h-0">
          <ChartPanel title="BTC/USD vs. Kalshi Target (Candlestick)">
            <BtcCandlestickChart
              candles={candles ?? []}
              showPatterns={showPatterns}
              viewKey={viewKey}
              targetPrice={marketData?.market?.floor_strike}
              targetLabel="Target"
            />
          </ChartPanel>
        </div>

        <div className="border-r border-[#e0e3eb] min-h-0">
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
          <ChartPanel title="Kalshi YES Probability (smoothed, orderbook mid)">
            <BtcProbabilityChart snapshots={snapshots ?? []} viewKey={historyRange} />
          </ChartPanel>
        </div>
      </div>
    </div>
  )
}
