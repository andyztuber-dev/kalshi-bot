"""Public, resumable KXBTC15M research downloader. No authenticated API calls."""
import asyncio
import json
from datetime import datetime
from pathlib import Path

import httpx
import numpy as np
import pandas as pd

from backend.btcmarket.hybrid_model import KALSHI_API, market_window, kalshi_features

MINUTES = (1, 5, 10)
FEATURES = (
    "midpoint", "spread", "price", "volume", "open_interest", "log_strike",
    "mid_change", "mid_volatility", "price_range", "total_volume_log",
    "interest_change",
)
DEPTH_FEATURES = ("book_imbalance", "yes_bid_depth_log", "no_bid_depth_log")
BTC_FEATURES = ("btc_distance", "btc_volatility", "btc_momentum")
ADAPTIVE_FEATURES = ("btc_kalman_distance","btc_volatility_regime")


def research_rows(market, candles):
    """Each feature row sees only candles completed by its decision minute."""
    window = market_window(market)
    if window is None or market.get("result") not in ("yes", "no"):
        return []
    start, close, strike = window
    try:
        settled = datetime.fromisoformat(market["settlement_ts"].replace("Z", "+00:00")).timestamp()
    except (KeyError, AttributeError, TypeError, ValueError):
        return []
    if not np.isfinite(settled) or settled < close:
        return []
    candles = {c.get("end_period_ts"): c for c in candles}
    result = []
    for minute in MINUTES:
        cut = start + minute * 60
        prefix = [candles.get(start + n * 60) for n in range(1, minute + 1)]
        if any(c is None for c in prefix):
            continue
        obs = [kalshi_features(c, strike) for c in prefix]
        if any(c is None for c in obs):
            continue
        mids = np.array([c["midpoint"] for c in obs])
        prices = np.array([c["price"] for c in obs])
        volume = sum(float(c["volume_fp"]) for c in prefix)
        latest = obs[-1]
        result.append({
            **{k: float(latest[k]) for k in ("midpoint", "spread", "price", "volume", "open_interest", "log_strike")},
            "mid_change": float(mids[-1] - mids[0]),
            "mid_volatility": float(np.std(np.diff(mids))) if len(mids) > 1 else 0.,
            "price_range": float(np.max(prices) - np.min(prices)),
            "total_volume_log": float(np.log1p(volume)),
            "interest_change": float(latest["open_interest"] - obs[0]["open_interest"]),
            "yes_ask": float(latest["yes_ask"]), "no_ask": float(latest["no_ask"]),
            "strike": strike, "minute": minute, "ticker": market["ticker"],
            "timestamp": cut, "close_ts": close, "settled_at": settled,
            "target": int(market["result"] == "yes"),
        })
    return result


async def get_json(client, path, params):
    for attempt in range(5):
        response = await client.get(KALSHI_API + path, params=params)
        if response.status_code == 429 or response.status_code >= 500:
            if attempt < 4:
                try:
                    delay = float(response.headers.get("Retry-After", 2 ** (attempt + 1)))
                except ValueError:
                    delay = 2 ** (attempt + 1)
                await asyncio.sleep(min(120, max(1, delay)))
                continue
        response.raise_for_status()
        return response.json()
    raise RuntimeError("retry limit")


async def iter_markets(client, limit):
    seen = set()
    for path in ("/markets", "/historical/markets"):
        cursor = None
        while len(seen) < limit:
            params = {"series_ticker": "KXBTC15M", "limit": min(200, limit-len(seen))}
            if path == "/markets":
                params["status"] = "settled"
            if cursor:
                params["cursor"] = cursor
            data = await get_json(client, path, params)
            for m in data.get("markets", []):
                ticker = m.get("ticker")
                if ticker and ticker not in seen:
                    seen.add(ticker)
                    yield m, path.startswith("/historical")
                    if len(seen) == limit:
                        return
            new_cursor = data.get("cursor")
            if not new_cursor or new_cursor == cursor or not data.get("markets"):
                break
            cursor = new_cursor


async def collect(limit, cache_path):
    """Cache complete contract observations incrementally; restart safely after interruption."""
    cache_path = Path(cache_path)
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    cached = {}
    if cache_path.exists():
        for line in cache_path.read_text().splitlines():
            try:
                entry = json.loads(line)
                cached[entry["ticker"]] = entry["rows"]
            except (ValueError, KeyError):
                continue
    complete = set()
    batch = []
    async with httpx.AsyncClient(timeout=60) as client:
        async def flush(group):
            if not group:
                return
            if group[0][1]:
                data = {}
                for market, _ in group:
                    start, _, _ = market_window(market)
                    obj = await get_json(client, f"/historical/markets/{market['ticker']}/candlesticks",
                                         {"start_ts": start, "end_ts": start+600, "period_interval": 1})
                    data[market["ticker"]] = obj.get("candlesticks", [])
                    await asyncio.sleep(.5)
            else:
                starts = [market_window(market)[0] for market, _ in group]
                obj = await get_json(client, "/markets/candlesticks", {
                    "market_tickers": ",".join(m["ticker"] for m, _ in group),
                    "start_ts": min(starts), "end_ts": max(starts)+600,
                    "period_interval": 1, "include_latest_before_start": "false",
                })
                data = {m["market_ticker"]: m["candlesticks"] for m in obj.get("markets", [])}
            with cache_path.open("a") as fh:
                for market, _ in group:
                    ticker = market["ticker"]
                    # Don't mark an omitted ticker completed; retry next run.
                    if ticker not in data:
                        continue
                    rows = research_rows(market, data[ticker])
                    cached[ticker] = rows
                    fh.write(json.dumps({"ticker": ticker, "rows": rows}, allow_nan=False) + "\n")
            await asyncio.sleep(1)

        async for market, historical in iter_markets(client, limit):
            if market_window(market) is None:
                continue
            ticker = market["ticker"]
            complete.add(ticker)
            if ticker in cached:
                continue
            # Group neighboring windows: API limits total queried candle periods.
            if batch and (len(batch) >= 20 or historical != batch[0][1] or
                          abs(market_window(market)[0]-market_window(batch[0][0])[0])>19*900):
                await flush(batch)
                batch = []
            batch.append((market, historical))
        await flush(batch)
    return pd.DataFrame([r for t in complete for r in cached.get(t, [])])


def causal_kalman(prices, timestamps):
    """Fixed scalar random-walk filter, reset at missing intervals; no future observations."""
    values=[]
    state=None; variance=1e-6; last=None
    for price,ts in zip(prices,timestamps):
        if not np.isfinite(price) or price<=0:
            state=None;values.append(np.nan);last=ts;continue
        x=np.log(price)
        if state is None or last is None or ts-last!=60:
            state=x;variance=1e-6
        else:
            variance+=1e-7
            gain=variance/(variance+1e-6)
            state+=gain*(x-state);variance*=1-gain
        values.append(np.exp(state));last=ts
    return values


def attach_point_in_time(rows, depth=None, btc=None):
    """Optional observed depth and closed Coinbase candles; never invent historical depth."""
    out = rows.copy()
    if depth is not None and not depth.empty:
        # Depth snapshot fields must have been captured on or before decision.
        d = depth.copy().rename(columns={"timestamp": "depth_ts"})
        for col in DEPTH_FEATURES:
            d[col] = pd.to_numeric(d[col], errors="coerce")
        out = pd.merge_asof(out.sort_values("timestamp"), d[["ticker", "depth_ts", *DEPTH_FEATURES]].sort_values("depth_ts"),
                            left_on="timestamp", right_on="depth_ts", by="ticker", direction="backward", tolerance=15)
    if btc is not None and not btc.empty:
        btc = btc.sort_values("closed_at").drop_duplicates("closed_at").copy()
        returns = np.log(btc["close"].where(btc["close"]>0)).diff()
        valid = btc["closed_at"].diff().eq(60).rolling(15).sum().eq(15)
        btc["btc_volatility"] = returns.rolling(15).std().where(valid)
        btc["btc_momentum"] = btc["close"].pct_change(5, fill_method=None).where(valid)
        btc["filtered_close"]=causal_kalman(btc["close"],btc["closed_at"])
        long=returns.rolling(60).std().where(btc["closed_at"].diff().eq(60).rolling(60).sum().eq(60))
        btc["btc_volatility_regime"]=btc["btc_volatility"]/long.where(long>0)
        out = pd.merge_asof(out.sort_values("timestamp"), btc[["closed_at", "close", "btc_volatility", "btc_momentum","filtered_close","btc_volatility_regime"]].sort_values("closed_at"),
                            left_on="timestamp", right_on="closed_at", direction="backward", tolerance=60)
        out["btc_distance"] = out["close"]/out["strike"]-1
        out["btc_kalman_distance"]=out["filtered_close"]/out["strike"]-1
        out = out.drop(columns=["close","filtered_close"])
    return out


async def collect_coinbase(data, cache_path):
    """Download closed BTC-USD exchange candles, separately from Kalshi's BRTI settlement."""
    from datetime import timezone
    cache = Path(cache_path)
    cache.parent.mkdir(parents=True, exist_ok=True)
    observed = {}
    if cache.exists():
        old = pd.read_csv(cache)
        observed.update({int(r.closed_at): float(r.close) for r in old.itertuples()})
    start = int(data.timestamp.min()) - 20*60
    end = int(data.timestamp.max())
    def iso(ts): return datetime.fromtimestamp(ts, timezone.utc).isoformat()
    async with httpx.AsyncClient(timeout=30) as client:
        for a in range(start,end,299*60):
            b=min(a+299*60,end)
            if all(t in observed for t in range(a+60,b+1,60)):
                continue
            for attempt in range(5):
                response=await client.get("https://api.exchange.coinbase.com/products/BTC-USD/candles",
                    params={"granularity":60,"start":iso(a),"end":iso(b)})
                if response.status_code==429 or response.status_code>=500:
                    if attempt<4:
                        await asyncio.sleep(2**(attempt+1))
                        continue
                response.raise_for_status()
                break
            for row in response.json():
                closed=int(row[0])+60
                if a<closed<=b and float(row[5])>0 and float(row[4])>0:
                    observed[closed]=float(row[4])
            pd.DataFrame(sorted(observed.items()), columns=["closed_at","close"]).to_csv(cache,index=False)
            await asyncio.sleep(.3)
    return pd.DataFrame(sorted(observed.items()),columns=["closed_at","close"])


def read_recorded_depth(data):
    """Optional read-only extraction from an existing DB, restricted to research tickers."""
    from datetime import timezone
    from sqlalchemy import select
    from backend.models.database import SessionLocal, KxBtcOrderbookSnapshot as Book
    result = []
    with SessionLocal() as db:
        for row in data[["ticker","timestamp"]].drop_duplicates().itertuples(index=False):
            cut = datetime.fromtimestamp(row.timestamp,timezone.utc).replace(tzinfo=None)
            lower = datetime.fromtimestamp(row.timestamp-15,timezone.utc).replace(tzinfo=None)
            book = db.execute(select(Book).where(Book.ticker==row.ticker,
                Book.timestamp>=lower, Book.timestamp<=cut).order_by(Book.timestamp.desc()).limit(1)).scalar_one_or_none()
            if book is None or book.imbalance is None:
                continue
            try:
                # Opposite ask ladder equals the corresponding resting bid ladder.
                yes = sum(float(qty) for _,qty in json.loads(book.no_asks_json))
                no = sum(float(qty) for _,qty in json.loads(book.yes_asks_json))
                if not np.isfinite(yes+no) or min(yes,no)<0:
                    continue
                result.append({"ticker":book.ticker,
                    "timestamp":int(book.timestamp.replace(tzinfo=timezone.utc).timestamp()),
                    "book_imbalance":float(book.imbalance),
                    "yes_bid_depth_log":float(np.log1p(yes)),
                    "no_bid_depth_log":float(np.log1p(no))})
            except (TypeError,ValueError):
                continue
    return pd.DataFrame(result,columns=["ticker","timestamp",*DEPTH_FEATURES]).drop_duplicates(["ticker","timestamp"])
