"""Read-only market context: authenticated BRTI and book, public Kraken.
New inputs are research data, not automatically injected into trained models.
"""
import asyncio
import json
import logging
import math
import time
from datetime import datetime
from collections import deque
import aiohttp
from backend.btcmarket import fast_stream
from backend.data.kalshi_client import KalshiClient, kalshi_credentials_present

log = logging.getLogger(__name__)
index_tick = None
index_fast = None
kraken = None
book = None
tasks = []

def recent(stamp, now, max_age=10):
    return stamp is not None and -2 <= now-stamp <= max_age

def accept_index(message, now=None):
    global index_tick, index_fast
    now = time.time() if now is None else now
    typ = message.get("type")
    if typ not in ("cfbenchmarks_value", "cfbenchmarks_value_5hz"):
        return False
    try:
        msg = message["msg"]
        if msg["index_id"] != "BRTI":
            return False
        if typ == "cfbenchmarks_value_5hz":
            p, stamp = float(msg["value_usd"]), float(msg["source_ts_ms"])/1000
            previous = index_fast
        else:
            raw = json.loads(msg["data"])
            if raw["id"] != "BRTI":
                return False
            p, stamp = float(raw["value"]), float(raw["time"])/1000
            previous = index_tick
        if not math.isfinite(p) or p <= 0 or not recent(stamp,now) or (previous and stamp < previous["event_at"]):
            return False
        result = {"price":p,"event_at":stamp,"received_at":now}
        if typ == "cfbenchmarks_value":
            for key, name in (("avg_60s_data","trailing"),("last_60s_windowed_average_15min","final_minute")):
                item=msg.get(key)
                if item:
                    v,n = float(item["value"]),int(item["window_size"])
                    if math.isfinite(v) and v>0 and 0<n<=60:
                        result[name]={"average":v,"count":n,"window_start":float(item["window_start_ts_ms"])/1000}
            index_tick=result
        else:
            index_fast=result
        return True
    except (KeyError, TypeError, ValueError, OverflowError):
        return False

def accept_kraken(message, now=None):
    global kraken
    now=time.time() if now is None else now
    if message.get("channel")!="ticker" or message.get("type") not in ("snapshot","update"):
        return False
    try:
        x=message["data"][0]
        if x["symbol"]!="BTC/USD":
            return False
        stamp=datetime.fromisoformat(x["timestamp"].replace("Z","+00:00")).timestamp()
        bid,ask=float(x["bid"]),float(x["ask"])
        if not math.isfinite(bid) or not math.isfinite(ask) or not 0<bid<=ask or not recent(stamp,now):
            return False
        if kraken and stamp<kraken["event_at"]:
            return False
        kraken={"mid":(bid+ask)/2,"bid":bid,"ask":ask,"event_at":stamp,"received_at":now}
        return True
    except (KeyError,TypeError,ValueError,IndexError):
        return False

class Book:
    """Rebuild from a snapshot; a missing sequence invalidates the book."""
    def __init__(self,ticker):
        self.ticker=ticker
        self.levels=None
        self.seq=None
        self.sid=None
        self.received_at=None
    def accept(self,msg,now=None):
        now=time.time() if now is None else now
        typ=msg.get("type")
        if typ not in ("orderbook_snapshot","orderbook_delta"):
            return False
        try:
            x=msg["msg"]
            if x["market_ticker"] != self.ticker:
                return False
            seq,sid=int(msg["seq"]),int(msg["sid"])
            if typ=="orderbook_snapshot":
                levels={}
                for side in ("yes","no"):
                    pairs={}
                    for p,q in x.get(side+"_dollars_fp") or []:
                        p,q=float(p),float(q)
                        if not (math.isfinite(p) and math.isfinite(q) and 0<p<1 and q>0):
                            raise ValueError("invalid level")
                        pairs[p]=q
                    levels[side]=pairs
                self.levels,self.seq,self.sid=levels,seq,sid
            else:
                if self.levels is None or self.sid!=sid or seq!=self.seq+1:
                    self.levels=None
                    return False
                p,d=float(x["price_dollars"]),float(x["delta_fp"])
                side=x["side"]
                if not math.isfinite(p) or not math.isfinite(d) or not 0<p<1 or side not in self.levels:
                    raise ValueError("invalid delta")
                q=self.levels[side].get(p,0)+d
                if q < -1e-7:
                    raise ValueError("negative quantity")
                if q<=1e-7:
                    self.levels[side].pop(p,None)
                else:
                    self.levels[side][p]=q
                self.seq=seq
            self.received_at=now
            return True
        except (KeyError,TypeError,ValueError,OverflowError):
            self.levels=None
            return False
    def context(self,now):
        if self.levels is None or not recent(self.received_at,now,15):
            return None
        y=sum(self.levels["yes"].values())
        n=sum(self.levels["no"].values())
        if not y+n:
            return None
        return {"ticker":self.ticker,"yes_bid_depth":y,"no_bid_depth":n,
                "imbalance":(y-n)/(y+n),"yes_levels":len(self.levels["yes"]),
                "no_levels":len(self.levels["no"]),"received_at":self.received_at}

async def brti_loop():
    global index_tick,index_fast
    client=KalshiClient()
    delay=2
    while True:
        if not kalshi_credentials_present():
            await asyncio.sleep(10)
            continue
        try:
            headers=client._sign_request("GET","",full_path="/trade-api/ws/v2")
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=None,connect=5,sock_connect=5)) as session:
                async with session.ws_connect(fast_stream.KALSHI_WS,headers=headers,heartbeat=15,receive_timeout=20) as ws:
                    for i,channel in enumerate(("cfbenchmarks_value","cfbenchmarks_value_5hz"),1):
                        await ws.send_json({"id":i,"cmd":"subscribe","params":{"channels":[channel],"index_ids":["BRTI"]}})
                    async for frame in ws:
                        if frame.type==aiohttp.WSMsgType.TEXT and accept_index(frame.json()):
                            delay=2
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            log.warning("BRTI stream unavailable (%s)",type(exc).__name__)
        finally:
            index_tick=index_fast=None
        await asyncio.sleep(delay)
        delay=min(delay*2,60)

async def kraken_loop():
    global kraken
    delay=2
    while True:
        try:
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=None,connect=5,sock_connect=5)) as session:
                async with session.ws_connect("wss://ws.kraken.com/v2",heartbeat=15,receive_timeout=20) as ws:
                    await ws.send_json({"method":"subscribe","params":{"channel":"ticker","symbol":["BTC/USD"],"event_trigger":"bbo"}})
                    async for frame in ws:
                        if frame.type==aiohttp.WSMsgType.TEXT and accept_kraken(frame.json()):
                            delay=2
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            log.warning("Kraken unavailable (%s)",type(exc).__name__)
        finally:
            kraken=None
        await asyncio.sleep(delay)
        delay=min(delay*2,60)

async def book_loop():
    global book
    client=KalshiClient()
    delay=2
    while True:
        ticker=fast_stream.active_ticker()
        if not ticker or not kalshi_credentials_present():
            await asyncio.sleep(3)
            continue
        try:
            headers=client._sign_request("GET","",full_path="/trade-api/ws/v2")
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=None,connect=5,sock_connect=5)) as session:
                async with session.ws_connect(fast_stream.KALSHI_WS,headers=headers,heartbeat=15) as ws:
                    await ws.send_json({"id":1,"cmd":"subscribe","params":{"channels":["orderbook_delta"],"market_tickers":[ticker]}})
                    book=Book(ticker)
                    while fast_stream.active_ticker()==ticker:
                        try:
                            frame=await ws.receive(timeout=1)
                        except asyncio.TimeoutError:
                            continue
                        if frame.type!=aiohttp.WSMsgType.TEXT:
                            if frame.type in (aiohttp.WSMsgType.CLOSED,aiohttp.WSMsgType.CLOSE,aiohttp.WSMsgType.ERROR):
                                break
                            continue
                        msg=frame.json()
                        if msg.get("type")=="error":
                            break
                        if msg.get("type") in ("orderbook_snapshot","orderbook_delta"):
                            if not book.accept(msg):
                                break # reconnect to require a fresh snapshot
                            delay=2
                    if fast_stream.active_ticker()!=ticker:
                        delay=0
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            log.warning("Book stream unavailable (%s)",type(exc).__name__)
        finally:
            book=None
        await asyncio.sleep(delay)
        delay=min(max(delay*2,2),30)

def context(ticker, now, coinbase=None):
    choices=[x for x in (index_tick,index_fast) if x and recent(x["event_at"],now) and recent(x["received_at"],now)]
    index=max(choices,key=lambda x:x["event_at"]) if choices else None
    per_second=index_tick if index_tick and recent(index_tick["event_at"],now,3) else None
    k=kraken if kraken and recent(kraken["event_at"],now) else None
    depth=book.context(now) if book and book.ticker==ticker else None
    if depth:
        depth["source"]="websocket"
    elif ticker:
        from backend.btcmarket.orderbook import cached_public_depth
        depth=cached_public_depth(ticker,now)
    return {"kalshi_auth_configured":kalshi_credentials_present(),"brti":index,"brti_1hz":per_second,"kraken":k,"book":depth,
            "cross_exchange_spread": k["mid"]-coinbase if k and coinbase else None}

def start():
    if not tasks:
        tasks.extend(asyncio.create_task(f()) for f in (brti_loop,kraken_loop,book_loop))
async def stop():
    for t in tasks: t.cancel()
    await asyncio.gather(*tasks,return_exceptions=True)
    tasks.clear()
