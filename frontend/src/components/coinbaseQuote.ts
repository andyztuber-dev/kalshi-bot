// Public display-only market data. Never enters any prediction path.
export type SpotTick={price:number;eventAt:number;receivedAt:number;sequence?:number}
export const MAX_SPOT_AGE=5
const FRESH_FUTURE_TOLERANCE=2
export const coinbaseSocketUrl='wss://ws-feed.exchange.coinbase.com'

export function parseTicker(raw:unknown,serverNow:number,receivedAt:number,previous?:SpotTick|null):SpotTick|null {
  if(!raw||typeof raw!=='object')return null
  const m=raw as Record<string,unknown>
  if(m.type!=='ticker'||m.product_id!=='BTC-USD'||typeof m.time!=='string'||
     (typeof m.price!=='string'&&typeof m.price!=='number'))return null
  const price=Number(m.price),eventAt=Date.parse(m.time)/1000
  if(!Number.isFinite(price)||price<=0||!Number.isFinite(eventAt)||
     !Number.isFinite(serverNow)||eventAt>serverNow+FRESH_FUTURE_TOLERANCE||
     serverNow-eventAt>MAX_SPOT_AGE)return null
  const sequence=typeof m.sequence==='number'&&Number.isSafeInteger(m.sequence)?m.sequence:undefined
  if(previous&&(eventAt<previous.eventAt||
       (sequence!==undefined&&previous.sequence!==undefined&&sequence<=previous.sequence)))return null
  return {price,eventAt,receivedAt,sequence}
}

export function chooseSpot(direct:SpotTick|null,fallback:SpotTick|null,serverNow:number,localNow:number){
  const fresh=(t:SpotTick|null):t is SpotTick=>!!t&&Number.isFinite(t.price)&&t.price>0&&
    Number.isFinite(t.eventAt)&&Number.isFinite(t.receivedAt)&&serverNow-t.eventAt>=-FRESH_FUTURE_TOLERANCE&&
    serverNow-t.eventAt<=MAX_SPOT_AGE&&localNow-t.receivedAt>=0&&localNow-t.receivedAt<=MAX_SPOT_AGE*1000
  if(fresh(direct)&&(!fresh(fallback)||direct.eventAt>=fallback.eventAt))return {tick:direct,source:'direct' as const}
  if(fresh(fallback))return {tick:fallback,source:'fallback' as const}
  return {tick:null,source:'none' as const}
}

// Only BTC display components subscribe. Candles and prediction inputs stay immutable.
const listeners = new Set<(price:number|null)=>void>()
let displayed:number|null=null
export function publishSpot(price:number|null){
  if(displayed===price)return
  displayed=price
  listeners.forEach(listener=>listener(price))
}
export function observeSpot(listener:(price:number|null)=>void){
  listeners.add(listener)
  listener(displayed)
  return ()=>{listeners.delete(listener)}
}
