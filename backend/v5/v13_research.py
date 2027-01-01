"""Independent, in-memory V13 diagnostics. No access to decision journals."""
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
        await asyncio.gather(job,return_exceptions=True)
