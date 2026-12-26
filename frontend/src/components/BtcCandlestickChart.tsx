import {observeSpot} from './coinbaseQuote'
import { useEffect, useRef } from 'react'
import { createChart, CrosshairMode, type IChartApi, type ISeriesApi, type IPriceLine, type SeriesMarker, type Time } from 'lightweight-charts'
import type { BtcCandle } from '../types'
import { detectPatterns } from '../utils/candlePatterns'
import { dedupeByTime } from '../utils/dedupeByTime'

const PATTERN_COLORS: Record<string, string> = {
  'Doji': '#787b86',
  'Hammer': '#26d6a0',
  'Inverted Hammer': '#26d6a0',
  'Shooting Star': '#f05263',
  'Bullish Engulfing': '#26d6a0',
  'Bearish Engulfing': '#f05263',
}

export function BtcCandlestickChart({ liveBtc, candles, showPatterns = true, viewKey, targetPrice, targetLabel = 'Target' }: {
  liveBtc?:boolean; candles: BtcCandle[]; showPatterns?: boolean; viewKey?: string; targetPrice?: number | null; targetLabel?: string
}) {
  const containerRef = useRef<HTMLDivElement>(null)
  const chartRef = useRef<IChartApi | null>(null)
  const candleSeriesRef = useRef<ISeriesApi<'Candlestick'> | null>(null)
  const volumeSeriesRef = useRef<ISeriesApi<'Histogram'> | null>(null)
  const targetLineRef = useRef<IPriceLine | null>(null)
  const hasFitRef = useRef(false)

  useEffect(() => {
    if (!containerRef.current) return

    const chart = createChart(containerRef.current, {
      layout: { background: { color: '#101722' }, textColor: '#cbd5e1', fontFamily: "-apple-system, 'Trebuchet MS', Roboto, Ubuntu, sans-serif", fontSize: 12 },
      grid: { vertLines: { color: '#202c3b' }, horzLines: { color: '#202c3b' } },
      crosshair: { mode: CrosshairMode.Normal, vertLine: { color: '#9598a1', labelBackgroundColor: '#131722' }, horzLine: { color: '#9598a1', labelBackgroundColor: '#131722' } },
      rightPriceScale: { borderColor: '#334155' },
      timeScale: { borderColor: '#334155', timeVisible: true, secondsVisible: false, rightOffset: 5 },
      autoSize: true,
    })

    const candleSeries = chart.addCandlestickSeries({
      upColor: '#26d6a0',
      downColor: '#f05263',
      borderVisible: false,
      wickUpColor: '#26d6a0',
      wickDownColor: '#f05263',
      priceFormat: { type: 'price', precision: 2, minMove: 0.01 },
    })
    candleSeries.priceScale().applyOptions({ scaleMargins: { top: 0.10, bottom: 0.24 } })

    const volumeSeries = chart.addHistogramSeries({
      priceFormat: { type: 'volume' },
      priceScaleId: '',
    })
    volumeSeries.priceScale().applyOptions({ scaleMargins: { top: 0.8, bottom: 0 } })

    chartRef.current = chart
    candleSeriesRef.current = candleSeries
    volumeSeriesRef.current = volumeSeries
    hasFitRef.current = false

    return () => {
      chart.remove()
      chartRef.current = null
    }
  }, [])

  useEffect(()=>{
    const series=candleSeriesRef.current
    if(!liveBtc||!series)return
    series.applyOptions({priceLineVisible:false,lastValueVisible:false})
    let line:IPriceLine|undefined
    return observeSpot(price=>{
      if(price===null){
        if(line)series.removePriceLine(line)
        line=undefined
      }else if(line)line.applyOptions({price})
      else line=series.createPriceLine({price,color:'#22d3ee',lineWidth:1,lineStyle:0,axisLabelVisible:true,title:'BTC'})
    })
  },[liveBtc])

  // A deliberate filter change (interval/lookback) should re-fit the view;
  // a background data refresh at the same filter should never touch it.
  useEffect(() => {
    hasFitRef.current = false
  }, [viewKey])

  useEffect(() => {
    if (!candleSeriesRef.current || !volumeSeriesRef.current || !chartRef.current) return
    if (candles.length === 0) {
      candleSeriesRef.current.setData([])
      volumeSeriesRef.current.setData([])
      candleSeriesRef.current.setMarkers([])
      hasFitRef.current = false
      return
    }

    const deduped = dedupeByTime(candles)

    // Preserve whatever the user was looking at (pan/zoom) across data refreshes.
    const savedRange = hasFitRef.current ? chartRef.current.timeScale().getVisibleLogicalRange() : null

    candleSeriesRef.current.setData(
      deduped.map(c => ({ time: c.time as Time, open: c.open, high: c.high, low: c.low, close: c.close }))
    )
    volumeSeriesRef.current.setData(
      deduped.map(c => ({
        time: c.time as Time,
        value: c.volume,
        color: c.close >= c.open ? 'rgba(38,214,160,0.32)' : 'rgba(240,82,99,0.32)',
      }))
    )

    if (showPatterns) {
      const patterns = detectPatterns(deduped)
      const markers: SeriesMarker<Time>[] = patterns.map(p => ({
        time: p.time as Time,
        position: p.bullish ? 'belowBar' : 'aboveBar',
        color: PATTERN_COLORS[p.pattern] ?? '#787b86',
        shape: p.bullish ? 'arrowUp' : 'arrowDown',
        text: p.pattern,
      }))
      candleSeriesRef.current.setMarkers(markers)
    } else {
      candleSeriesRef.current.setMarkers([])
    }

    if (savedRange) {
      chartRef.current.timeScale().setVisibleLogicalRange(savedRange)
    } else {
      chartRef.current.timeScale().fitContent()
      hasFitRef.current = true
    }
  }, [candles, showPatterns, viewKey])

  useEffect(() => {
    if (!candleSeriesRef.current) return
    if (targetLineRef.current) {
      candleSeriesRef.current.removePriceLine(targetLineRef.current)
      targetLineRef.current = null
    }
    if (targetPrice) {
      targetLineRef.current = candleSeriesRef.current.createPriceLine({
        price: targetPrice,
        color: '#eeb54c',
        lineWidth: 1,
        lineStyle: 2,
        axisLabelVisible: true,
        title: targetLabel,
      })
    }
  }, [targetPrice, targetLabel])

  return <div ref={containerRef} className="w-full h-full" />
}
