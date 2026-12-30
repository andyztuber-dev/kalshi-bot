"""Slow public data: bounded, asynchronous and never allowed to delay a decision."""
import asyncio
import csv
import io
import json
import math
import statistics
import time
import xml.etree.ElementTree as ET
from datetime import datetime,timezone,timedelta


async def get(session,url,params=None,raw=False):
    async with session.get(url,params=params,timeout=12) as response:
        response.raise_for_status()
        data=bytearray()
        async for chunk in response.content.iter_chunked(65536):
            data.extend(chunk)
            if len(data)>5_000_000:
                raise ValueError('large response')
    return data.decode('utf-8-sig') if raw else json.loads(data)


async def deribit(session):
    rows=(await get(session,'https://www.deribit.com/api/v2/public/get_book_summary_by_currency',
                    dict(currency='BTC',kind='option')))['result']
    totals={'P':0.,'C':0.}
    iv=weight=0.
    for row in rows:
        kind=row['instrument_name'].split('-')[-1]
        if kind not in totals:
            continue
        oi=float(row.get('open_interest') or 0)
        totals[kind]+=oi
        if row.get('mark_iv') and oi>0:
            iv+=oi*float(row['mark_iv'])
            weight+=oi
    ratio=totals['P']/totals['C']
    return dict(label=f'Deribit · IV ponderada {iv/weight:.1f}% · put/call {ratio:.2f}',value=ratio)


async def options(session):
    try:
        return await deribit(session)
    except Exception:
        rows=(await get(session,'https://api.bybit.com/v5/market/tickers',
                        dict(category='option',baseCoin='BTC')))['result']['list']
        totals={'P':0.,'C':0.}
        iv=weight=0.
        for r in rows:
            kind=r['symbol'].split('-')[3]
            if kind not in totals:
                continue
            oi=float(r.get('openInterest') or 0)
            totals[kind]+=oi
            if r.get('markIv') and oi>0:
                iv+=oi*float(r['markIv'])*100
                weight+=oi
        ratio=totals['P']/totals['C']
        return dict(label=f'Bybit · IV ponderada {iv/weight:.1f}% · put/call {ratio:.2f}',value=ratio)


async def cme(session):
    url='https://publicreporting.cftc.gov/resource/gpe5-46if.json'
    row=(await get(session,url,{'cftc_contract_market_code':'133741','$limit':'1',
              '$order':'report_date_as_yyyy_mm_dd DESC'}))[0]
    net=int(float(row['asset_mgr_positions_long']))-int(float(row['asset_mgr_positions_short']))
    oi=int(float(row['open_interest_all']))
    date=row['report_date_as_yyyy_mm_dd'][:10]
    return dict(label=f'CME · CFTC semanal {date} · gestores {net:+d} contratos netos',value=net/oi)


async def chain(session):
    # Outputs may include change. Never infer owner, exchange or direction.
    root='https://mempool.space/api'
    block=(await get(session,root+'/blocks/tip/hash',raw=True)).strip()
    if len(block)!=64 or not all(c in '0123456789abcdef' for c in block):
        raise ValueError('bad block')
    rows=await get(session,root+'/block/'+block+'/txs')
    outputs=[o['value']/1e8 for r in rows[1:] for o in r['vout']]
    n=sum(v>=100 for v in outputs)
    height=rows[0]['status']['block_height']
    return dict(label=f'Bloque {height} · {n} salidas ≥100 BTC en {len(rows)-1} transacciones muestreadas',
                value=n)


async def fed(session):
    body=await get(session,'https://www.federalreserve.gov/feeds/press_monetary.xml',raw=True)
    item=ET.fromstring(body).find('.//item')
    title=item.findtext('title','').strip()[:150]
    date=item.findtext('pubDate','')[:16]
    if not title:
        raise ValueError()
    return dict(label=f'Fed · {date} · {title}')


def correlation(a,b):
    dates=sorted(set(a)&set(b))[-61:]
    if len(dates)<21:
        raise ValueError('too little history')
    def returns(data):
        return [math.log(data[y]/data[x]) for x,y in zip(dates,dates[1:])]
    return round(statistics.correlation(returns(a),returns(b)),3),len(dates)-1,dates[-1]


async def fred(session,key):
    since=(datetime.now(timezone.utc)-timedelta(days=140)).date().isoformat()
    data=await get(session,'https://fred.stlouisfed.org/graph/fredgraph.csv',
                   dict(id=key,cosd=since),True)
    rows=list(csv.reader(io.StringIO(data)))
    return {a:float(b) for a,b in rows[1:] if b not in ('','.','NA') and float(b)>0}


async def daily(session,key):
    a,b=await asyncio.gather(fred(session,'CBBTCUSD'),fred(session,key))
    rho,n,day=correlation(a,b)
    label='Nasdaq Composite' if key=='NASDAQCOM' else 'Dólar amplio'
    return dict(label=f'{label} · r {rho:+.2f} · {n} retornos diarios hasta {day}',value=rho)


async def bars(session,key):
    r=await get(session,'https://api.kraken.com/0/public/OHLC',dict(pair=key,interval='15'))
    rows=next(v for k,v in r['result'].items() if k!='last')
    return {int(row[0]):float(row[4]) for row in rows[:-1] if float(row[4])>0}


async def crypto(session,key):
    a,b=await asyncio.gather(bars(session,'XBTUSD'),bars(session,key))
    rho,n,stamp=correlation(a,b)
    if time.time()-stamp>2400:
        raise ValueError('old data')
    name='ETH' if key=='ETHUSD' else 'PAXG (oro tokenizado)'
    return dict(label=f'{name} · r {rho:+.2f} · {n} retornos de 15 min',value=rho)


async def context(session,cache):
    async def loop(key,fn,interval,*args):
        while True:
            try:
                item=await fn(session,*args)
                if not math.isfinite(item.get('value',0)):
                    raise ValueError()
                cache[key]=dict(**item,seen=time.time(),ttl=interval*2)
            except Exception as exc:
                cache[key]=dict(error=str(getattr(exc,'status',type(exc).__name__)),seen=time.time(),ttl=interval*2)
            await asyncio.sleep(interval if 'error' not in cache[key] else min(interval,300))
    await asyncio.gather(loop('Opciones',options,120),loop('CME',cme,10800),
        loop('Blockchain',chain,300),loop('Fed',fed,600),loop('Nasdaq',daily,14400,'NASDAQCOM'),
        loop('Dólar',daily,14400,'DTWEXBGS'),loop('ETH',crypto,900,'ETHUSD'),loop('Oro',crypto,900,'PAXGUSD'))


async def deep(session,m):
    # Independent 100-level snapshots, never mix them into the previous engines.
    while True:
        try:
            data=await get(session,'https://api.bybit.com/v5/market/orderbook',
                           dict(category='spot',symbol='BTCUSDT',limit='100'))
            r=data['result']
            n=min(100,len(r['b']),len(r['a']))
            if n>=50 and abs(time.time()-int(r['ts'])/1000)<5:
                x,y=[sum(float(a[1])/(1+i/25) for i,a in enumerate(r[k][:n])) for k in ('b','a')]
                if min(x,y)>0 and math.isfinite(x+y):
                    m.deep=(time.time(),n,(x-y)/(x+y))
        except Exception:
            await asyncio.sleep(30)
        await asyncio.sleep(4)
