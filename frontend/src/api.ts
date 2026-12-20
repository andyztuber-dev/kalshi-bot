import axios from 'axios'
import type { DashboardData, Trade, BotStats, WeatherForecast, WeatherSignal, BacktestData, WhaleTrade, WhaleStats, BtcCandle, KxBtcMarket, KxBtcSnapshot } from './types'

const API_BASE = import.meta.env.VITE_API_URL || window.location.origin

const api = axios.create({
  baseURL: `${API_BASE}/api`,
})

export async function fetchDashboard(): Promise<DashboardData> {
  const { data } = await api.get<DashboardData>('/dashboard')
  return data
}

export async function fetchStats(): Promise<BotStats> {
  const { data } = await api.get<BotStats>('/stats')
  return data
}

export async function fetchTrades(): Promise<Trade[]> {
  const { data } = await api.get<Trade[]>('/trades')
  return data
}

export async function fetchWeatherForecasts(): Promise<WeatherForecast[]> {
  const { data } = await api.get<WeatherForecast[]>('/weather/forecasts')
  return data
}

export async function fetchWeatherSignals(): Promise<WeatherSignal[]> {
  const { data } = await api.get<WeatherSignal[]>('/weather/signals')
  return data
}

export async function runScan(): Promise<{ status: string; timestamp: string }> {
  const { data } = await api.post('/run-scan')
  return data
}

export async function startBot(): Promise<{ status: string; is_running: boolean }> {
  const { data } = await api.post('/bot/start')
  return data
}

export async function stopBot(): Promise<{ status: string; is_running: boolean }> {
  const { data } = await api.post('/bot/stop')
  return data
}

export async function resetBot(): Promise<{ status: string; trades_deleted: number; new_bankroll: number }> {
  const { data } = await api.post('/bot/reset')
  return data
}

export async function settleTradesApi(): Promise<{ settled_count: number }> {
  const { data } = await api.post('/settle-trades')
  return data
}

export async function fetchBacktest(lookbackDays = 365): Promise<BacktestData> {
  const { data } = await api.get<BacktestData>('/backtest/nyc', { params: { lookback_days: lookbackDays } })
  return data
}

export async function fetchWhales(minUsd = 0, limit = 200): Promise<WhaleTrade[]> {
  const { data } = await api.get<WhaleTrade[]>('/whales', { params: { min_usd: minUsd, limit } })
  return data
}

export async function fetchWhaleStats(): Promise<WhaleStats> {
  const { data } = await api.get<WhaleStats>('/whales/stats')
  return data
}

export async function runWhaleScan(): Promise<{ status: string; timestamp: string }> {
  const { data } = await api.post('/whales/scan')
  return data
}

export type BtcInterval = '1m' | '5m' | '15m' | '1h' | '6h' | '1d'
export type BtcLookback = '1d' | '3d' | '1w' | '1m'

export async function fetchBtcCandles(interval: BtcInterval = '1m', lookback: BtcLookback = '1d'): Promise<BtcCandle[]> {
  const { data } = await api.get<BtcCandle[]>('/btc/candles', { params: { interval, lookback } })
  return data
}

export async function fetchBtcMarket(): Promise<{ market: KxBtcMarket | null }> {
  const { data } = await api.get<{ market: KxBtcMarket | null }>('/btc/market')
  return data
}

export async function fetchBtcHistory(range: '1h' | '1d' | '1w' | '1m' = '1d'): Promise<KxBtcSnapshot[]> {
  const { data } = await api.get<KxBtcSnapshot[]>('/btc/history', { params: { range } })
  return data
}

export async function fetchKalshiCandles(range: '1h' | '1d' | '1w' | '1m' = '1d'): Promise<BtcCandle[]> {
  const { data } = await api.get<BtcCandle[]>('/btc/kalshi-candles', { params: { range } })
  return data
}


export type HybridValidation = {
  accuracy: number
  samples: number
  brier_score: number
  log_loss: number
  selected_method?: string
  hybrid_accuracy?: number
  hybrid_brier?: number
  hybrid_beats_market_on_test?: boolean
  market_baseline_brier?: number
  market_baseline_accuracy?: number
  train_samples?: number
  validation_samples?: number
}
export type HybridPrediction = {
  status: string
  ticker?: string
  prediction?: { up: number; down: number }
  validation?: HybridValidation
  method?: string
  market_midpoint?: number
  hybrid_prediction?: { up: number; down: number }
  due?: number
  contracts?: number
  reference_price?: number
  reference_time?: number
  generated_at?: number
  horizon_seconds?: number
}
export type PredictionHistory = {
  no_close?: number
  total: number
  correct: number
  incorrect: number
  pending: number
  history: {
    ticker: string
    due: number
    outcome: string
    final_price?: number | null
    official_result?: string | null
    response: { method?: string; reference_price: number; prediction: { up: number; down: number } }
  }[]
}
export async function fetchHybridPrediction(source: 'kalshi' | 'coinbase'): Promise<HybridPrediction> {
  const { data } = await api.get<HybridPrediction>(source === 'kalshi' ? '/btc/kalshi-prediction' : '/btc/hybrid')
  return data
}
export async function fetchPredictionHistory(source: 'kalshi' | 'coinbase'): Promise<PredictionHistory> {
  const { data } = await api.get<PredictionHistory>(source === 'kalshi' ? '/btc/kalshi-prediction-history' : '/btc/hybrid-history')
  return data
}

export type ResearchMetric = {
  accuracy: number
  brier: number
  log_loss: number
  samples: number
  simulated_at_ask: {net_pnl: number; net_roi: number | null; hypothetical_contracts: number}
  simulated_stress_2c: {net_pnl: number; net_roi: number | null}
}
type ResearchMinute = {
  status: string
  train: number
  validation: number
  test: number
  selected_on_validation?: string
  selected_beats_market_test?: boolean
  test_metrics?: Record<string, ResearchMetric>
}
export type ResearchReport = {
  status: string
  generated_at?: string
  requested_contracts?: number
  observed_contracts?: number
  collection_status?: string
  depth_available?: boolean
  coinbase_context_available?: boolean
  variants?: Record<string, Record<string, ResearchMinute>>
}
export async function fetchResearchReport(version="latest"): Promise<ResearchReport> {
  const {data} = await api.get<ResearchReport>('/btc/research-report',{params:{version}})
  return data
}

export type LiveFeed = {
  server_at: number
  spot: number | null
  spot_trade_at: number | null
  spot_received_at?: number | null
  spot_source?: "rest" | "websocket"
  market_source?: "rest" | "websocket"
  market_event_at?: number | null
  market_observed_at: number | null
  spot_fresh: boolean
  market_fresh: boolean
  close: number | null
  market: KxBtcMarket | null
  kalshi_target?: {ticker:string;floor_strike:number;open_time:string;close_time:string;confirmed_at:number} | null
  forecast: {ticker:string; generated_at:number; close:number; gbm_yes:number; brti_yes?:number|null; regime?:{ratio:number;label:string}|null; market_yes:number; spot:number; strike:number; seconds_remaining:number} | null
  agreement?:{status:string;models:number;min_yes?:number;max_yes?:number;spread?:number}
  context?: {kalshi_auth_configured?:boolean;brti:{price:number;event_at:number}|null; brti_1hz:{price:number;event_at:number;trailing?:{average:number;count:number};final_minute?:{average:number;count:number}}|null; kraken:{mid:number;event_at:number}|null; book:{imbalance:number;yes_bid_depth:number;no_bid_depth:number;received_at:number;source?:string}|null;cross_exchange_spread:number|null}
  learned: {ticker:string; yes:number; generated_at:number} | null
}
export async function fetchLiveFeed(): Promise<LiveFeed> {
  const {data} = await api.get<LiveFeed>('/btc/live-feed')
  return data
}

export const BTC_STREAM_URL = `${API_BASE}/api/btc/live-stream`


export type ForwardAudit = {status:string;days:number;contracts:number;snapshots:number;settled:number;metrics:{model:string;minute:number;samples:number;accuracy:number;brier:number;accuracy_interval_95?:[number,number];matched_market_samples?:number;market_accuracy_matched?:number|null;brier_improvement_matched?:number|null;simulation?:{quoted_contracts:number;net_pnl:number|null;net_roi:number|null;stress_contracts:number;stress_roi:number|null};calibration?:{bin:number;samples:number;predicted_yes:number;observed_yes:number}[]}[];simulation:boolean}
export async function fetchForwardAudit():Promise<ForwardAudit>{
  const {data}=await api.get<ForwardAudit>('/btc/forward-audit')
  return data
}

export type NeuralReport = {
  status: string
  contracts?: number
  reports?: Record<string, {minutes?: Record<string,{selected_on_validation:string;test:Record<string,{accuracy:number;brier:number;samples:number;cost_stress:{net_roi:number|null}}>} >}>
}
export async function fetchNeuralReport(): Promise<NeuralReport> {
  const {data} = await api.get<NeuralReport>('/btc/neural-report')
  return data
}

type DirectionMetric = {samples:number;accuracy:number|null;brier:number|null}
export type DirectionReport = {status:string;raw_candles?:number;test?:number;test_rolling?:number;selected_on_validation?:string;test_beats_neutral?:boolean;test_metrics?:Record<string,DirectionMetric>}
export type DirectionAudit = {status:string;fixed?:boolean;no_close?:number;records:number;pending:number;rolling:DirectionMetric;nonoverlapping:DirectionMetric}
export async function fetchDirectionReport():Promise<DirectionReport>{
  const {data}=await api.get<DirectionReport>('/btc/direction-report');return data
}
export async function fetchDirectionAudit():Promise<DirectionAudit>{
  const {data}=await api.get<DirectionAudit>('/btc/direction-audit');return data
}
