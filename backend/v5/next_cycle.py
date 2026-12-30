"""BTC +02:49. Independent predictions and history, read-only opening inputs."""
import asyncio
import json
import logging
import math
import sqlite3
import time
from contextlib import closing
from datetime import datetime
from statistics import NormalDist

import httpx
from fastapi import APIRouter, Response
from backend.btcmarket import coinbase_windows as cb
from . import ROOT, STEP, delayed, history_panel as hp, quality

router = APIRouter(prefix='/next-cycle')
log = logging.getLogger(__name__)
task = None
state = {}
DELAY = 169
NORMAL = NormalDist()


def init(db):
    db.execute("""CREATE TABLE IF NOT EXISTS forecast(
        t INTEGER PRIMARY KEY CHECK(t%900=0),
        made REAL NOT NULL CHECK(made>=t+169 AND made<t+172),
        data TEXT NOT NULL)""")


def opening(root,t,now):
    with closing(hp.reader(root/'journal.sqlite3')) as db:
        signals=hp.windows(db,t,t+STEP,min(now,t+DELAY),False,True)[t]
        if not signals:
            return None
        ref=signals.get('v5',next(iter(signals.values())))['reference']
        scores={k:d['probability'] for k,d in signals.items() if d['reference']==ref}
        v8=db.execute('SELECT score FROM microstructure_calls WHERE t=? AND reference=? AND made<=?',
                      (t,ref,min(t+DELAY,now))).fetchone()
        if v8:
            scores['v8']=v8[0]
        a=db.execute('SELECT data FROM adaptive_calls WHERE t=? AND made<=?',(t,min(now,t+DELAY))).fetchone()
        ctx=json.loads(a[0]).get('context') if a else {}
        return ref,scores,ctx or {}


def calculate(t,source,bars,point,past):
    if not source or not point:
        return None
    observed,received,price=point
    cutoff=t+DELAY
    if not (cutoff-5<=observed<=received<=cutoff and math.isfinite(price) and price>0):
        return None
    ref,raw,ctx=source
    # The first close is exactly the start of the previous quarter.
    bars=cb.clean(bars,t-STEP-60,t+120,60)
    if len(bars)!=18 or bars[15][4]!=ref:
        return None
    prices=[b[4] for b in bars]+[price]
    changes=[math.log(y/x) for x,y in zip(prices,prices[1:])]
    scale=math.sqrt(sum(x*x for x in changes)/(17+49/60))
    if not scale:
        return None
    remaining=(STEP-DELAY)/60
    z=math.log(price/ref)/(scale*math.sqrt(remaining))
    # Same conditional drift/diffusion update as the 3/5 min views, fractional time.
    scores={}
    for k,p in raw.items():
        prior=NORMAL.inv_cdf(max(.001,min(.999,p)))
        scores[k]=max(.001,min(.999,NORMAL.cdf(z+prior*math.sqrt(remaining/15))))
    if not scores:
        return None
    picks={}
    if 'v6' in scores:
        choices=delayed.choices(scores,past,t,ctx)
        for k,v in choices.items():
            picks[k]=dict(model=v['model'],score=v['score'])
    # V9 at this cutoff uses only votes already available here.
    pool=('v6','transformer','tcn','lstm','cat','v5','xgb','hybrid','flow')
    votes=[scores[k]>=.5 for k in pool if k in scores]
    side=price>ref
    retreat=(1 if side else -1)*sum(changes[-2:]) < -scale*math.sqrt(1+49/60)
    if abs(z)>=1 and not retreat and len(votes)>=4 and votes.count(side)*3>=len(votes)*2:
        picks['v9']=dict(model='v9',score=int(side))
    return dict(ref=ref,price=price,observed=observed,received=received,
                start_price=prices[0],scores=scores,picks=picks,
                regime=ctx.get('regime'),trend=ctx.get('trend'))


def store(db,t,made,data):
    if not data or not t+DELAY<=made<t+DELAY+3 or data['received']>t+DELAY:
        return False
    with db:
        return db.execute('INSERT OR IGNORE INTO forecast VALUES(?,?,?)',
                          (t,made,json.dumps(data,allow_nan=False))).rowcount==1


def records(root,now):
    with closing(hp.reader(root/'next-cycle.sqlite3')) as db:
        rows=[dict(t=r['t'],made=r['made'],**json.loads(r['data']))
              for r in db.execute('SELECT * FROM forecast WHERE made<=? ORDER BY t DESC',(now,))]
    if not rows:
        return []
    with closing(hp.reader(root/'journal.sqlite3')) as src:
        start=rows[-1]['t']
        fixes=quality.verified(src,start,now,now)
        prices={}
        for table in ('calls','recovery_calls'):
            for r in src.execute(f"""SELECT t,json_extract(data,'$.reference') ref,final FROM {table}
                    WHERE t>=? AND checked>=t+900 AND checked<=?""",(start,now)):
                prices[r['t']]=(r['ref'],fixes.get(r['t'],r['final']))
    for row in rows:
        ref,close=prices.get(row['t'],(None,None))
        final=close if ref==row['ref'] and close and close>0 else None
        row.update(final=final,y=int(final>ref) if final else None)
    return rows


def report(root,now):
    t=int(now//STEP)*STEP
    rows=records(root,now)
    history=[]
    for row in rows:
        row['scores'].update({k:v['score'] for k,v in row['picks'].items()})
        if len(history)<192:
            history.append(dict(t=row['t'],made=row['made'],observed=row['observed'],
                ref=row['ref'],price=row['price'],close=row['final'],actual=row['y'],
                signals={k:int(p>=.5) for k,p in row['scores'].items()},
                picks={k:v['model'] for k,v in row['picks'].items()}))
    source=opening(root,t,now)
    return dict(t=t,ref=source[0] if source else None,history=history,
                stats=delayed.models(rows),updated=now)


async def quote(client):
    response=await client.get('https://api.exchange.coinbase.com/products/BTC-USD/ticker')
    response.raise_for_status()
    d=response.json()
    return datetime.fromisoformat(d['time'].replace('Z','+00:00')).timestamp(),time.time(),float(d['price'])


async def watch(client,db,t):
    cutoff=t+DELAY
    bars=[]
    source=None
    past=[]
    point=None
    while time.time()<cutoff:
        now=time.time()
        if now<cutoff-8 and (len(bars)!=18 or not source):
            try:
                bars,_=await cb.minutes(client,t+120,18)
                source=await asyncio.to_thread(opening,ROOT,t,time.time())
                past=[r for r in await asyncio.to_thread(records,ROOT,now)
                      if r['t']<t and r['y'] is not None]
            except Exception:
                log.exception('BTC +169 preparation')
        if now>=cutoff-8:
            from backend.btcmarket import candles
            tick=candles.get_latest_tick()
            stamp=candles.get_latest_trade_timestamp()
            if tick and stamp and now-3<=stamp<=now:
                if not point or stamp>point[0]:
                    point=(stamp,now,tick[1])
            elif cutoff-now>1:
                try:
                    q=await asyncio.wait_for(quote(client),min(.85,cutoff-now-.1))
                    if q[0]<=q[1]<=cutoff and (not point or q[0]>point[0]):
                        point=q
                except (TimeoutError,httpx.HTTPError,KeyError,ValueError):
                    pass
        await asyncio.sleep(max(0,min(cutoff-time.time(),.1 if now>=cutoff-8 else 1)))
    data=await asyncio.to_thread(calculate,t,source,bars,point,past)
    if not store(db,t,time.time(),data):
        log.warning('BTC +169 skipped: bars=%d source=%s tick=%s',len(bars),bool(source),bool(point))


async def monitor():
    global state
    ROOT.mkdir(exist_ok=True,parents=True)
    with closing(sqlite3.connect(ROOT/'next-cycle.sqlite3')) as db:
        init(db)
        async with httpx.AsyncClient(timeout=4) as client:
            while True:
                try:
                    now=time.time()
                    t=int(now//STEP)*STEP
                    if t+123<=now<t+DELAY:
                        await watch(client,db,t)
                    state=await asyncio.to_thread(report,ROOT,time.time())
                except Exception:
                    log.exception('BTC +169 observer')
                now=time.time()
                await asyncio.sleep(max(.05,min(8,t+123-now)) if now<t+123 else min(8,STEP-now%STEP+.02))


@router.on_event('startup')
async def start():
    global task
    task=asyncio.create_task(monitor())


@router.on_event('shutdown')
async def stop():
    if task:
        task.cancel()
        await asyncio.gather(task,return_exceptions=True)


@router.get('/status')
def status(response: Response):
    response.headers['Cache-Control']='no-store'
    now=time.time()
    t=int(now//STEP)*STEP
    if state.get('t')!=t or now-state.get('updated',0)>65:
        return dict(server=now,**report(ROOT,now))
    return dict(server=now,**state)
