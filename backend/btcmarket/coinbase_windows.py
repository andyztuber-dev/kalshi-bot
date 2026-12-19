"""Closed BTC-USD bars shared by the fixed forecasts, never a trade or a quote."""
import math
from datetime import datetime, timezone

import httpx

PUBLIC = "https://api.coinbase.com/api/v3/brokerage/market"
EXCHANGE = "https://api.exchange.coinbase.com/products/BTC-USD/candles"
HYBRID_BARS = 60
V5_BARS = 241
CLOSE_GRACE = 300
STEP = 900
RETRY_ERRORS = (httpx.HTTPError, ValueError, KeyError, TypeError, OverflowError)


def clean(rows, start, end, step):
    """Canonical OHLCV, unique by minute. Never use a placeholder or a partial bar."""
    good = {}
    for row in rows:
        try:
            raw, *values = row
            t = int(raw)
            o,h,l,p,v = map(float, values)
            if (float(raw) == t and start <= t and t + step <= end and t % step == 0
                    and all(math.isfinite(x) for x in (o,h,l,p,v))
                    and 0 < l <= min(o,p) <= max(o,p) <= h and v > 0):
                good[t] = (t,o,h,l,p,v)
        except (ValueError, TypeError, OverflowError):
            continue
    return [good[t] for t in sorted(good)]


async def candles(client, start, end, step):
    if step not in (60,STEP) or start >= end or end-start > 349*step:
        raise ValueError("invalid candle range")
    response = await client.get(PUBLIC+"/products/BTC-USD/candles", params={
        "start":start, "end":end, "granularity":{60:"ONE_MINUTE",STEP:"FIFTEEN_MINUTE"}[step]})
    response.raise_for_status()
    raw = response.json()["candles"]
    return clean(((c.get("start"),c.get("open"),c.get("high"),c.get("low"),c.get("close"),c.get("volume"))
                  for c in raw if isinstance(c,dict)), start,end,step)


async def exchange(client, start, end):
    # Use the same product, with the other Coinbase API's field order.
    def iso(t):
        return datetime.fromtimestamp(t,timezone.utc).isoformat()
    response = await client.get(EXCHANGE, params={"start":iso(start),"end":iso(end),"granularity":60})
    response.raise_for_status()
    raw = response.json()
    if not isinstance(raw,list):
        raise ValueError("unexpected Exchange payload")
    return clean(((c[0],c[3],c[2],c[1],c[4],c[5]) for c in raw
                  if isinstance(c,list) and len(c)==6),start,end,60)


def streak(rows, end):
    n = 0
    for r in reversed(rows):
        if r[0] != end-(n+1)*60:
            break
        n += 1
    return n


async def minutes(client, end, required, *, primary=candles, count=None):
    """Request only completed minutes. A hole is never bridged by forward fill."""
    count = count or required
    if not 1 <= required <= count <= 300 or end % 60:
        raise ValueError("invalid minute window")
    start = end-count*60
    error = None
    try:
        rows = clean(await primary(client,start,end,60),start,end,60)
    except RETRY_ERRORS as exc:
        rows, error = [], exc
    if streak(rows,end) >= required:
        return rows, "advanced"
    try:
        other = await exchange(client, end-required*60, end)
    except RETRY_ERRORS:
        if error is not None:
            raise error
        if not rows:
            raise
        return rows, "advanced"
    merged = {r[0]:r for r in other}
    merged.update({r[0]:r for r in rows})
    source = "both" if rows and len(merged)>len(rows) else "advanced" if rows else "exchange"
    return [merged[t] for t in sorted(merged)],source


def coverage(rows, end, source):
    n = streak(rows,end)
    def earliest(required):
        if not n:
            return None
        ready = end + max(0,required-n)*60
        return ((ready+STEP-1)//STEP)*STEP
    return dict(through=end, last_close=rows[-1][0]+60 if rows else None,
                consecutive=n, source=source, hybrid_need=HYBRID_BARS, v5_need=V5_BARS,
                hybrid_at=earliest(HYBRID_BARS), v5_at=earliest(V5_BARS))


def retry_delay(age):
    return 15 if age < CLOSE_GRACE else 300 if age < 3600 else 3600
