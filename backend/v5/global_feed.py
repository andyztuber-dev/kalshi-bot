"""Public feeds only. UTC receipt time gates every observation."""
import asyncio
import json
import logging
import math
import time
from collections import deque
from datetime import datetime

import aiohttp

WINDOW = 1068
feeds = {
    'Coinbase': ('wss://ws-feed.exchange.coinbase.com', [
        dict(type='subscribe', product_ids=['BTC-USD'], channels=['ticker','matches'])]),
    'Kraken': ('wss://ws.kraken.com/v2', [
        dict(method='subscribe', params=dict(channel='ticker',symbol=['BTC/USD'],event_trigger='bbo')),
        dict(method='subscribe', params=dict(channel='trade',symbol=['BTC/USD'],snapshot=False))]),
    'Bitstamp': ('wss://ws.bitstamp.net', [
        dict(event='bts:subscribe',data=dict(channel=c+'_btcusd')) for c in ('order_book','live_trades')]),
    'Binance': ('wss://data-stream.binance.vision/stream?streams=btcusdt@depth5@100ms/btcusdt@aggTrade', []),
    'OKX': ('wss://ws.okx.com:8443/ws/v5/public', [
        dict(op='subscribe',args=[dict(channel=c,instId='BTC-USDT') for c in ('books5','trades')])]),
    'Bybit': ('wss://stream.bybit.com/v5/public/spot', [
        dict(op='subscribe',args=['orderbook.1.BTCUSDT','publicTrade.BTCUSDT'])]),
    'Bybit futures': ('wss://stream.bybit.com/v5/public/linear', [
        dict(op='subscribe',args=['allLiquidation.BTCUSDT','tickers.BTCUSDT'])])
}


def iso(s):
    return datetime.fromisoformat(s.replace('Z','+00:00')).timestamp()


class Market:
    def __init__(self):
        self.book = None
        self.trade = None
        self.rows = deque(maxlen=WINDOW+3)
        self.oi = self.rate = None
        self.provider = self.issue = None
        self.drop = 0
        self.levels = []

    def row(self, now):
        s = int(now)
        if not self.rows or self.rows[-1][0]!=s:
            # time, net flow, volume, large trade flow, liquidation flow, depth reduction
            self.rows.append([s,0.,0.,0.,0.,0.])
        return self.rows[-1]

    def levels_update(self,now,bids,asks):
        self.quote(now,bids[0],asks[0])
        if self.book and self.book[0]==now:
            self.levels=[(float(r[0]),sign*float(r[1])) for rows,sign in ((bids,1),(asks,-1))
                         for r in rows[:5] if 0<float(r[1])<1e6]

    def quote(self,now,b,a):
        bid,ask,x,y = map(float,(b[0],a[0],b[1],a[1]))
        if not (0<bid<ask and x>0 and y>0 and math.isfinite(ask+x+y)):
            return
        if self.book:
            _,oldbid,oldask,u,v = self.book
            # A reduction may be execution OR cancellation.
            if oldbid==bid and oldask==ask:
                self.row(now)[5]+=max(0,v-y)-max(0,u-x)
        self.book = (now,bid,ask,x,y)
        self.levels=[(bid,x),(ask,-y)]

    def fill(self,now,ts,p,q,buy,liq=False):
        p,q = float(p),float(q)
        if not (-1<=now-ts<=5 and p>0 and q>0 and math.isfinite(p*q)):
            self.drop+=1
            return
        r=self.row(now)
        signed=q if buy else -q
        if liq:
            r[4]+=signed
            return
        self.trade=(now,p,ts)
        r[1]+=signed
        r[2]+=q
        if p*q>=100000:
            r[3]+=signed

    def receive(self,k,d,n):
        if k=='Coinbase':
            if d.get('type')=='ticker' and 'best_bid_size' in d:
                self.quote(n,[d['best_bid'],d['best_bid_size']],[d['best_ask'],d['best_ask_size']])
            elif d.get('type')=='match':
                self.fill(n,iso(d['time']),d['price'],d['size'],d['side']=='sell')
        elif k=='Kraken':
            for a in d.get('data',[]):
                if d.get('channel')=='ticker':
                    self.quote(n,[a['bid'],a['bid_qty']],[a['ask'],a['ask_qty']])
                elif d.get('channel')=='trade':
                    self.fill(n,iso(a['timestamp']),a['price'],a['qty'],a['side']=='buy')
        elif k=='Bitstamp':
            a=d.get('data',{})
            if d.get('event')=='trade':
                self.fill(n,int(a['microtimestamp'])/1e6,a['price'],a['amount'],a['type']==0)
            elif d.get('event')=='data' and abs(n-int(a['microtimestamp'])/1e6)<5:
                self.levels_update(n,a['bids'],a['asks'])
        elif k=='Binance':
            a=d['data']
            if 'bids' in a:
                self.levels_update(n,a['bids'],a['asks'])
            else:
                self.fill(n,a['T']/1000,a['p'],a['q'],not a['m'])
        elif k=='OKX':
            for a in d.get('data',[]):
                if 'bids' in a and abs(n-int(a['ts'])/1000)<5:
                    self.levels_update(n,a['bids'],a['asks'])
                elif 'px' in a:
                    self.fill(n,int(a['ts'])/1000,a['px'],a['sz'],a['side']=='buy')
        else:
            topic=d.get('topic','')
            a=d.get('data')
            if topic.startswith('orderbook') and abs(n-d['ts']/1000)<5:
                self.quote(n,a['b'][0],a['a'][0])
            elif topic.startswith('publicTrade'):
                for x in a:
                    self.fill(n,x['T']/1000,x['p'],x['v'],x['S']=='Buy')
            elif topic.startswith('allLiquidation'):
                for x in a:
                    self.fill(n,x['T']/1000,x['p'],x['v'],x['S']=='Sell',True)
            elif topic.startswith('tickers'):
                if a.get('openInterest'):
                    self.oi=(n,float(a['openInterest']))
                if a.get('fundingRate'):
                    self.rate=(n,float(a['fundingRate']))


async def stream(session,k,m):
    url,subs=feeds[k]
    backoff=1
    if k=='Binance':
        endpoints=[('Binance',url),('Binance.US',url.replace('data-stream.binance.vision','stream.binance.us:9443'))]
    else:
        endpoints=[(k,url)]
    index=0
    while True:
        provider,url=endpoints[index]
        if m.provider!=provider:
            m.rows.clear()
        m.provider=provider
        try:
            async with session.ws_connect(url,heartbeat=18,receive_timeout=35) as ws:
                for sub in subs:
                    await ws.send_json(sub)
                last=time.monotonic()
                connected=last
                m.issue=None
                async for msg in ws:
                    if msg.type!=aiohttp.WSMsgType.TEXT:
                        break
                    if time.monotonic()-last>18 and k.startswith('Bybit'):
                        await ws.send_json({'op':'ping'})
                        last=time.monotonic()
                    if k=='Binance' and provider=='Binance' and time.monotonic()-connected>30:
                        if not m.trade or time.time()-m.trade[0]>30 or not m.book or time.time()-m.book[0]>10:
                            raise TimeoutError('stale market feed')
                    if msg.data=='pong':
                        continue
                    d=json.loads(msg.data)
                    if d.get('error') or d.get('success') is False or d.get('event') in ('error','bts:error'):
                        raise ValueError('subscription')
                    try:
                        m.receive(k,d,time.time())
                    except (KeyError,ValueError,IndexError,TypeError):
                        m.drop+=1
                    backoff=1
        except Exception as e:
            m.issue='HTTP '+str(e.status) if isinstance(e,aiohttp.WSServerHandshakeError) else type(e).__name__
            logging.warning('V9 %s: %s',provider,m.issue)
            if k=='Binance' and getattr(e,'status',None) in (403,451) and provider=='Binance':
                endpoints=endpoints[1:]
        index=(index+1)%len(endpoints)
        m.book=m.trade=m.oi=m.rate=None
        await asyncio.sleep(backoff)
        backoff=min(60,backoff*2)
