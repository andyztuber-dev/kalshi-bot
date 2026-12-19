"""Market-data-only streaming. Never submits orders or exposes credentials."""
import asyncio
import logging
import math
import time
from datetime import datetime
from collections import deque

import aiohttp

from backend.btcmarket import kalshi_poll
from backend.data.kalshi_client import KalshiClient, kalshi_credentials_present

logger = logging.getLogger(__name__)
COINBASE_WS = "wss://ws-feed.exchange.coinbase.com"
KALSHI_WS = "wss://external-api-ws.kalshi.com/trade-api/ws/v2"
spot = None
trades = deque(maxlen=100000)
quotes = deque(maxlen=100000)
quote = None
_tasks = []


def accept_trade(message, now=None):
    """Coinbase match side is maker side; invert for aggressor flow."""
    now = time.time() if now is None else now
    if message.get("type") != "match" or message.get("product_id") != "BTC-USD":
        return
    try:
        stamp = datetime.fromisoformat(message["time"].replace("Z", "+00:00")).timestamp()
        size = float(message["size"])
        side = message["side"]
        if side not in ("buy", "sell") or not math.isfinite(size) or size <= 0 or not -2 <= now-stamp <= 10:
            return
        trade_id = int(message["trade_id"])
        if trades and trade_id <= trades[-1][2]:
            return
        trades.append((stamp, size if side == "sell" else -size, trade_id))
    except (KeyError, ValueError, TypeError):
        return

def _covered(cutoff, seconds):
    # Require consecutive trade IDs and recent observations at both boundaries.
    rows = [r for r in trades if cutoff-seconds-10 <= r[0] < cutoff]
    return bool(rows and rows[0][0] <= cutoff-seconds and rows[-1][0] >= cutoff-10
                and all(b[2]==a[2]+1 for a,b in zip(rows,rows[1:])))

async def recover_trades(session):
    # Public REST history; merge only consecutive IDs, never invent missing trades.
    recovered = {}
    cursor = None
    cutoff = time.time()-960
    for _ in range(200):
        params = {"limit":100}
        if cursor: params["after"]=cursor
        async with session.get("https://api.exchange.coinbase.com/products/BTC-USD/trades",params=params,timeout=aiohttp.ClientTimeout(total=8)) as resp:
            if resp.status == 429:
                await asyncio.sleep(2)
                continue
            if resp.status != 200:
                logger.warning("Coinbase recovery HTTP %s", resp.status)
                break
            batch = await resp.json()
            cursor = resp.headers.get("CB-AFTER")
        if not batch: break
        for r in batch:
            t=datetime.fromisoformat(r["time"].replace("Z","+00:00")).timestamp()
            q=float(r["size"])
            if q>0 and math.isfinite(q) and r["side"] in ("buy","sell"):
                recovered[int(r["trade_id"])]=(t,q if r["side"]=="sell" else -q,int(r["trade_id"]))
        if recovered:
            merged = {**recovered, **{r[2]:r for r in trades}}
            trades.clear()
            trades.extend(sorted(merged.values(),key=lambda r:r[2])[-100000:])
        if (recovered and min(r[0] for r in recovered.values())<=cutoff) or not cursor: break
        await asyncio.sleep(.35)
    recovered.update({r[2]:r for r in trades})
    trades.clear()
    trades.extend(sorted(recovered.values(),key=lambda r:r[2])[-100000:])

def flow_at(cutoff, seconds=60):
    rows = [q for t,q,_ in trades if cutoff-seconds <= t < cutoff]
    if not rows or not _covered(cutoff, seconds):
        return None
    volume = sum(abs(q) for q in rows)
    return {"cvd": sum(rows), "imbalance": sum(rows)/volume, "volume": volume, "trades": len(rows)}

def formula_features(cutoff):
    """Research inputs only, strictly before the forecast boundary."""
    ticks = [r for r in quotes if cutoff-60 <= r[0] < cutoff]
    result = {}
    if ticks:
        _, b, a, vb, va = ticks[-1]
        result["microprice_offset"] = (a*vb+b*va)/(vb+va)-(a+b)/2
        result["dom_top_imbalance"] = (vb-va)/(vb+va)
        if len(ticks)>1:
            ofi = 0.0
            for (_,b0,a0,vb0,va0),(_,b1,a1,vb1,va1) in zip(ticks,ticks[1:]):
                ofi += (vb1 if b1>=b0 else 0)-(vb0 if b1<=b0 else 0)-(va1 if a1<=a0 else 0)+(va0 if a1>=a0 else 0)
            result["ofi_sampled"] = ofi
    # Exponential event kernels, candidate Hawkes inputs; not fitted intensities.
    events = [(t,q) for t,q,_ in trades if cutoff-300 <= t < cutoff]
    if events and _covered(cutoff, 300):
        for tau in (5,30,60):
            result[f"hawkes_buy_kernel_{tau}"] = sum(math.exp(-(cutoff-t)/tau) for t,q in events if q>0)
            result[f"hawkes_sell_kernel_{tau}"] = sum(math.exp(-(cutoff-t)/tau) for t,q in events if q<0)
    return result

def accept_spot(message, now=None):
    """Only genuine, recent BTC-USD trades; reject invalid/out-of-order messages."""
    global spot
    now = time.time() if now is None else now
    if message.get("type") != "ticker" or message.get("product_id") != "BTC-USD":
        return False
    try:
        price = float(message["price"])
        stamp = datetime.fromisoformat(message["time"].replace("Z", "+00:00")).timestamp()
        if not math.isfinite(price) or price <= 0 or not -2 <= now-stamp <= 12:
            return False
        if spot and stamp < spot["event_at"]:
            return False
        spot = {"price": price, "event_at": stamp, "received_at": now}
        try:
            b,a,vb,va = (float(message[k]) for k in ("best_bid","best_ask","best_bid_size","best_ask_size"))
            if all(math.isfinite(v) for v in (b,a,vb,va)) and 0<b<=a and vb>0 and va>0:
                quotes.append((stamp,b,a,vb,va))
        except (KeyError,TypeError,ValueError):
            pass
        return True
    except (KeyError, TypeError, ValueError):
        return False


def accept_quote(message, ticker, now=None):
    global quote
    now = time.time() if now is None else now
    if message.get("type") != "ticker":
        return False
    try:
        data = message["msg"]
        if data["market_ticker"] != ticker:
            return False
        bid, ask = float(data["yes_bid_dollars"]), float(data["yes_ask_dollars"])
        stamp = float(data["ts_ms"])/1000
        if not (math.isfinite(bid) and math.isfinite(ask) and 0 <= bid <= ask <= 1 and -2 <= now-stamp <= 15):
            return False
        if quote and quote["ticker"] == ticker and stamp < quote["event_at"]:
            return False
        quote = {"ticker": ticker, "event_at": stamp, "received_at": now,
                 "yes_bid_dollars": bid,"yes_ask_dollars": ask,
                 "no_bid_dollars": round(1-ask, 4),"no_ask_dollars": round(1-bid, 4)}
        return True
    except (KeyError, TypeError, ValueError):
        return False


async def _consume_coinbase(ws, recovery):
    async for frame in ws:
        if recovery.done() and not recovery.cancelled() and recovery.exception():
            logger.warning("Coinbase trade recovery failed: %s", type(recovery.exception()).__name__)
            recovery = asyncio.create_task(asyncio.sleep(0))
        if frame.type == aiohttp.WSMsgType.TEXT:
            message=frame.json()
            accept_trade(message)
            accept_spot(message)
        elif frame.type == aiohttp.WSMsgType.ERROR:
            break

async def coinbase_loop():
    global spot
    delay = 1
    while True:
        try:
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=None, connect=5, sock_connect=5)) as session:
                async with session.ws_connect(COINBASE_WS, heartbeat=15, receive_timeout=10) as ws:
                    await ws.send_json({"type":"subscribe","product_ids":["BTC-USD"],"channels":["ticker","heartbeat","matches"]})
                    recovery = asyncio.create_task(recover_trades(session))
                    try:
                        await _consume_coinbase(ws, recovery)
                        delay = 1
                    finally:
                        recovery.cancel()
                        await asyncio.gather(recovery, return_exceptions=True)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.warning("Coinbase stream disconnected (%s); REST fallback", type(exc).__name__)
        finally:
            spot = None
            quotes.clear()
        await asyncio.sleep(delay)
        delay = min(delay*2,30)


def active_ticker():
    market, _ = kalshi_poll.cached_market()
    return market.get("ticker") if market else None


async def kalshi_loop():
    global quote
    client = KalshiClient()
    delay = 1
    while True:
        ticker = active_ticker()
        if not kalshi_credentials_present() or not ticker:
            await asyncio.sleep(2)
            continue
        try:
            headers = client._sign_request("GET", "", full_path="/trade-api/ws/v2")
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=None, connect=5, sock_connect=5)) as session:
                async with session.ws_connect(KALSHI_WS, headers=headers, heartbeat=15) as ws:
                    await ws.send_json({"id":1,"cmd":"subscribe","params":{"channels":["ticker"],"market_tickers":[ticker]}})
                    last_message = time.monotonic()
                    while active_ticker() == ticker:
                        try:
                            frame = await ws.receive(timeout=1)
                        except asyncio.TimeoutError:
                            if time.monotonic()-last_message>25:
                                break
                            continue
                        if frame.type != aiohttp.WSMsgType.TEXT:
                            if frame.type in (aiohttp.WSMsgType.CLOSE,aiohttp.WSMsgType.CLOSED,aiohttp.WSMsgType.ERROR):
                                break
                            continue
                        last_message = time.monotonic()
                        message = frame.json()
                        if message.get("type") == "error":
                            break
                        if accept_quote(message,ticker):
                            delay = 1
                    if active_ticker() != ticker:
                        delay = 0
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.warning("Kalshi ticker stream disconnected (%s); REST fallback", type(exc).__name__)
        finally:
            quote = None
        await asyncio.sleep(delay)
        delay = min(max(delay*2,1),30)


def start():
    if not _tasks:
        _tasks.extend([asyncio.create_task(coinbase_loop()), asyncio.create_task(kalshi_loop())])
        from backend.btcmarket.market_context import start as start_context
        start_context()


async def stop():
    from backend.btcmarket.market_context import stop as stop_context
    await stop_context()
    for task in _tasks:
        task.cancel()
    await asyncio.gather(*_tasks, return_exceptions=True)
    _tasks.clear()
