"""Independent V13 diagnostics. No access to decision journals."""
import asyncio
import json
import logging
import re
import time
import httpx
import numpy as np
from . import ROOT

log=logging.getLogger(__name__)
chain=None
model=None


def analyze(chart,now):
    t=chart['t']
    if not t<=now<t+900 or not 0<=now-chart['updated']<5:
        return
    rows=[(ts,p) for ts,p in chart['chart'] if t<=ts<=now and p>0]
    if not rows or now-rows[-1][0]>4:
        return
    # Only the most recent uninterrupted one-second sequence.
    start=0
    for i in range(1,len(rows)):
        if rows[i][0]-rows[i-1][0]!=1:
            start=i
    rows=rows[start:][-301:]
    if len(rows)<61:
        return
    prices=np.array([p for _,p in rows])
    changes=np.diff(np.log(prices))
    if not np.isfinite(changes).all() or not np.any(changes):
        return
    # Discrete exponential Hawkes: up/down price events, branching ratio .45.
    decay=np.exp(-1/8)
    def intensity(events):
        base=.55*events.mean()
        return float(base+.45*(1-decay)*np.dot(events[::-1],decay**np.arange(len(events))))
    up,down=intensity(changes>0),intensity(changes<0)
    result=dict(t=t,updated=now,n=len(changes),up=up,down=down)
    ref=chart.get('ref')
    if ref and ref>0:
        # Zero log drift, empirical per-second volatility, terminal draws only.
        sigma=float(np.std(changes,ddof=1))
        if sigma>0:
            rng=np.random.default_rng(int(t))
            end=prices[-1]*np.exp(rng.standard_normal(10000)*sigma*np.sqrt(t+900-rows[-1][0]))
            if np.isfinite(end).all():
                result.update(prob=float(np.mean(end>ref)),band=np.quantile(end,[.05,.95]).tolist(),ref=ref)
    return result


def block_sample(block,transactions,now):
    if not transactions or not transactions[0]['vin'][0].get('is_coinbase'):
        raise ValueError('Unexpected block sample')
    values=[]
    for tx in transactions[1:25]:
        if tx['status']['block_hash']!=block['id']:
            raise ValueError('Block mismatch')
        amount=sum(o['value'] for o in tx['vout'])/1e8
        values.append(amount)
    return dict(updated=now,height=block['height'],ts=block['timestamp'],hash=block['id'],
                count=len(values),large=sum(x>=100 for x in values),largest=max(values,default=0))


async def blocks():
    global chain
    async with httpx.AsyncClient(base_url='https://mempool.space/api/',timeout=8) as client:
        while True:
            try:
                block=(await client.get('blocks')).raise_for_status().json()[0]
                key=block['id']
                if not re.fullmatch('[0-9a-f]{64}',key):
                    raise ValueError()
                if not chain or chain['hash']!=key:
                    tx=(await client.get('block/'+key+'/txs')).raise_for_status().json()
                    chain=block_sample(block,tx,time.time())
                else:
                    chain=dict(chain,updated=time.time())
            except Exception as exc:
                log.warning('V13 blockchain %s',type(exc).__name__)
            await asyncio.sleep(60)


async def research():
    global model
    job=asyncio.create_task(blocks())
    bands=asyncio.create_task(ranges())
    try:
        while True:
            try:
                chart=json.loads((ROOT/'pro-v12.json').read_text())
                model=await asyncio.to_thread(analyze,chart,time.time())
            except FileNotFoundError:
                model=None
            except Exception:
                log.exception('V13 diagnostics')
                model=None
            await asyncio.sleep(2)
    finally:
        job.cancel()
        bands.cancel()
        await asyncio.gather(job,bands,return_exceptions=True)

# Display-only ranges. Never used by prepare(), decision() or the training journals.
blue = None
purple = None


def dynamic(chart, now, tape):
    t, market = chart['t'], chart['market']
    if not t <= now < t+900 or not 0 <= now-chart['updated'] < 4:
        return None
    tape.update((ts, p) for ts, p in chart['chart'] if t <= ts <= now and p > 0)
    for ts in list(tape):
        if ts < now-301:
            del tape[ts]
    rows = sorted(tape.items())
    if len(rows)<61 or now-rows[-1][0]>3 or market['venues']<3 or market['volume']<=0:
        return None
    stamps, prices = np.asarray(rows).T
    dt = np.diff(stamps)
    valid = dt == 1
    if valid.sum()<60 or not np.all(valid[-5:]):
        return None
    changes = np.diff(np.log(prices))
    sigma = float(np.std(changes[valid], ddof=1))
    if not np.isfinite(sigma) or sigma<=0:
        return None
    # Exponentially decaying excitation of up/down events in observed seconds.
    weights = np.exp(-(now-stamps[1:][valid])/8)
    signs = np.sign(changes[valid])
    hawkes = .55*signs.mean()+.45*(1-np.exp(-1/8))*np.dot(weights,signs)
    flow = np.clip(market['cvd']/market['volume'], -1, 1)
    book = np.clip(market['book'], -1, 1)
    # Experimental bounded location adjustment, at most 1/4 terminal std dev.
    tilt = .25*np.clip((hawkes+flow+book)/3, -1, 1)
    # Common draws remove artificial jitter between consecutive recalculations.
    draws = np.random.default_rng(int(t)).standard_normal(10000)
    ends = prices[-1]*np.exp((draws+tilt)*sigma*np.sqrt(t+900-now))
    low,high = np.quantile(ends,[.05,.95]).tolist()
    if 0<low<high<1e9:
        return dict(start=t,end=t+900,updated=now,low=low,high=high,
                    venues=market['venues'],samples=int(valid.sum()),priceAt=int(stamps[-1]))


def archive(forecast, band, now):
    import sqlite3
    from contextlib import closing
    # Independent append-only store. Capture both ranges together, once per close.
    with closing(sqlite3.connect(ROOT/'v13-bands.sqlite3',timeout=.5)) as db, db:
        db.execute('CREATE TABLE IF NOT EXISTS purple(start INTEGER PRIMARY KEY, payload TEXT)')
        db.execute('CREATE TABLE IF NOT EXISTS pairs(t INTEGER PRIMARY KEY, seen REAL, lo REAL, hi REAL, flo REAL, fhi REAL)')
        if forecast and forecast.get('status')=='ok' and forecast['start']<=now<forecast['end']:
            db.execute('INSERT OR IGNORE INTO purple VALUES(?,?)',
                       (forecast['start'],json.dumps(forecast,allow_nan=False)))
        if (band and forecast and forecast.get('status')=='ok' and not forecast.get('error')
                and band['start']==forecast['start'] and band['end']==forecast['end']
                and 0<=now-band['updated']<3 and now<band['end']):
            db.execute('INSERT OR IGNORE INTO pairs VALUES(?,?,?,?,?,?)',
                       (band['start'],now,band['low'],band['high'],forecast['low'],forecast['high']))
        row=db.execute('SELECT payload FROM purple ORDER BY start DESC LIMIT 1').fetchone()
        return json.loads(row[0]) if row else None


def coverage(history):
    import sqlite3
    from contextlib import closing
    path=ROOT/'v13-bands.sqlite3'
    if not path.exists():
        return
    finals={r['t']:r['final'] for r in history if r.get('final') is not None}
    with closing(sqlite3.connect(path.resolve().as_uri()+'?mode=ro',uri=True,timeout=.1)) as db:
        rows=list(db.execute('SELECT t,lo,hi,flo,fhi FROM pairs ORDER BY t DESC LIMIT 96'))
    closed=[(finals[t],a,b,c,d) for t,a,b,c,d in rows if t in finals]
    return dict(n=len(closed),blue=sum(a<=p<=b for p,a,b,c,d in closed),
                purple=sum(c<=p<=d for p,a,b,c,d in closed))


async def ranges():
    from . import lab
    global blue, purple
    tape={}
    last=None
    while True:
        now=time.time()
        try:
            chart=json.loads((ROOT/'pro-v12.json').read_text())
            blue=await asyncio.to_thread(dynamic,chart,now,tape)
        except (FileNotFoundError,ValueError,KeyError):
            blue=None
        except Exception:
            blue=None
            log.exception('V13 dynamic range')
        forecast=lab.external.get('range')
        key=(forecast.get('received') if forecast else None,
             blue['start'] if blue else None, bool(forecast and forecast.get('error')))
        if key!=last:
            try:
                purple=await asyncio.to_thread(archive,forecast,blue,time.time())
                last=key
            except Exception:
                log.exception('V13 range archive')
        await asyncio.sleep(max(.05,1+now-time.time()))
