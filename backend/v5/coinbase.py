"""Unauthenticated GET requests only. No account, trading or contract data."""
import math
import httpx

PUBLIC = "https://api.coinbase.com/api/v3/brokerage/market"


async def candles(client,start,end,step):
    if step not in (60,900) or start>=end or end-start>349*step:
        raise ValueError("invalid candle range")
    r = await client.get(PUBLIC+"/products/BTC-USD/candles",
                         params=dict(start=start,end=end,granularity={60:"ONE_MINUTE",900:"FIFTEEN_MINUTE"}[step]))
    r.raise_for_status()
    rows = []
    for c in r.json()["candles"]:
        t = int(c["start"])
        if not start<=t<end or t%step:
            continue
        o,h,l,p,v = (float(c[k]) for k in ("open","high","low","close","volume"))
        if all(map(math.isfinite,(o,h,l,p,v))) and 0<l<=min(o,p)<=max(o,p)<=h and v>0:
            rows.append((t,o,h,l,p,v))
    return sorted(rows)


async def book(client):
    r = await client.get(PUBLIC+"/product_book",params={"product_id":"BTC-USD","limit":10})
    r.raise_for_status()
    return r.json()


def client():
    return httpx.AsyncClient(timeout=httpx.Timeout(7.0,connect=4.0),
                             limits=httpx.Limits(max_connections=4,max_keepalive_connections=3))
