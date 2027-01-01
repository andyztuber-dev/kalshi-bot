"""Independent, forward-only BTC research. The production journal is read-only."""
import asyncio
import json
import logging
import math
import os
import sqlite3
import time
from contextlib import closing
from datetime import datetime

import httpx
from fastapi import APIRouter, Response

from . import ROOT, STEP, delayed, history_panel
from backend.btcmarket import coinbase_windows as cb

router=APIRouter(prefix='/api/lab')
log=logging.getLogger(__name__)
modes=(5,10,13)
pool=('v6','transformer','tcn','lstm','cat','v5','xgb','hybrid','flow')
external={}
state={}
tasks=[]


def evaluate(bars,t,m,ref,scores):
    cutoff=t+m*60
    closed=cb.clean(bars,cutoff-3660,cutoff,60)
    if len(closed)!=61 or ref<=0 or closed[-m-1][4]!=ref:
        return None
    prices=[b[4] for b in closed]
    returns=[math.log(b/a) for a,b in zip(prices,prices[1:])]
    scale=math.sqrt(sum(x*x for x in returns)/60)
    if not scale:
        return None
    delta=math.log(prices[-1]/ref)
    side=int(delta>0)
    sign=1 if side else -1
    strength=abs(delta)/(scale*math.sqrt(15-m))
    # A retreat over two closed minutes greater than one typical two-minute move.
    retreat=sign*sum(returns[-2:]) < -scale*math.sqrt(2)
    votes=[int(scores[k]>=.5) for k in pool if k in scores and isinstance(scores[k],(int,float)) and 0<=scores[k]<=1]
    support=votes.count(side)
    reason=('débil' if strength<.5 else 'moderado' if strength<1 else
            'retroceso' if retreat else 'pocos votos' if len(votes)<4 else
            'sin consenso' if support*3<len(votes)*2 else 'fuerte')
    return dict(ref=ref,price=prices[-1],strength=round(strength,4),votes=len(votes),
                support=support,retreat=retreat,reason=reason,baseline=side,
                signal=side if reason=='fuerte' else None)


def init(db):
    db.execute("""CREATE TABLE IF NOT EXISTS decisions(
        t INTEGER NOT NULL CHECK(t%900=0), m INTEGER NOT NULL CHECK(m IN (5,10,13)),
        made REAL NOT NULL CHECK(made>=t+m*60 AND made<t+m*60+45),
        data TEXT NOT NULL, PRIMARY KEY(t,m))""")


def write(db,t,m,made,data):
    if not t+m*60<=made<t+m*60+45:
        return False
    with db:
        return db.execute('INSERT OR IGNORE INTO decisions VALUES(?,?,?,?)',
                          (t,m,made,json.dumps(data,allow_nan=False))).rowcount==1


def source(t):
    with closing(history_panel.reader(ROOT/'journal.sqlite3')) as db:
        row=db.execute('SELECT data FROM delayed_calls WHERE t=? AND delay=5',(t,)).fetchone()
        return json.loads(row[0]) if row else None


async def capture(client,db,now):
    t=int(now//STEP)*STEP
    for m in modes:
        cutoff=t+60*m
        if not 2<=now-cutoff<45 or db.execute('SELECT 1 FROM decisions WHERE t=? AND m=?',(t,m)).fetchone():
            continue
        data=await asyncio.to_thread(source,t)
        if not data:
            continue
        bars,_=await cb.minutes(client,cutoff,61)
        result=evaluate(bars,t,m,data['ref'],data['scores'])
        if result:
            write(db,t,m,time.time(),result)


def compare(entries):
    totals={}
    for r in entries:
        y=r['actual']
        if y is None or r['signal'] is None:
            continue
        for key,side in r['others'].items():
            v=totals.setdefault(key,dict(n=0,hits=0,v9=0))
            v['n']+=1
            v['hits']+=int(side==y)
            v['v9']+=int(r['signal']==y)
    return totals


def report(now):
    with closing(history_panel.reader(ROOT/'v9.sqlite3')) as db:
        rows=[dict(t=r['t'],m=r['m'],made=r['made'],**json.loads(r['data']))
              for r in db.execute('SELECT * FROM decisions ORDER BY t DESC,m')]
    t=int(now//STEP)*STEP
    start=rows[-1]['t'] if rows else t
    with closing(history_panel.reader(ROOT/'journal.sqlite3')) as db:
        delayed_rows={m:{r['t']:r for r in delayed.records(db,m,now,start)} for m in (3,5)}
        v8={r['t']:r for r in db.execute('SELECT t,reference,score FROM microstructure_calls WHERE t>=?',(start,))}
    for row in rows:
        a=row['t']
        base=delayed_rows[5].get(a)
        row.update(actual=None,final=None,others={'baseline':row['baseline']})
        if not base or base['ref']!=row['ref']:
            continue
        row.update(actual=base['y'],final=base['final'])
        if base['initial'] is not None:
            row['others']['opening']=int(base['initial']>=.5)
        if a in v8 and v8[a]['reference']==row['ref']:
            row['others']['v8']=int(v8[a]['score']>=.5)
        for m in (3,5):
            peer=delayed_rows[m].get(a)
            if peer and peer['ref']==row['ref'] and peer['y']==row['actual']:
                for k,v in delayed.signals(peer).items():
                    row['others'][str(m)+'/'+k]=v['signal']
    summaries={}
    for m in modes:
        subset=[r for r in rows if r['m']==m]
        settled=[r for r in subset if r['actual'] is not None]
        summaries[m]=dict(pairs=compare(settled),closed=len(settled),
            baselineHits=sum(r['baseline']==r['actual'] for r in settled),
            skipped=sum(r['signal'] is None for r in settled),
            pending=len(subset)-len(settled))
    for r in rows:
        r.pop('others')
    return dict(updated=now,rows=rows[:288],summary=summaries)


async def monitor():
    global state
    ROOT.mkdir(exist_ok=True,parents=True)
    with closing(sqlite3.connect(ROOT/'v9.sqlite3')) as db:
        init(db)
        async with httpx.AsyncClient(timeout=6) as client:
            while True:
                try:
                    await capture(client,db,time.time())
                    if time.time()-state.get('updated',0)>9:
                        state=await asyncio.to_thread(report,time.time())
                except Exception:
                    log.exception('V9 monitor')
                await asyncio.sleep(3)


def stamp(s):
    return datetime.fromisoformat(s.replace('Z','+00:00')).timestamp()


def parse(key,d,now):
    if key=='degen':
        v=d['overall']
        if d.get('stale'): raise Expired()
        if v['signals']!=v['wins']+v['losses']:
            raise ValueError()
        return dict(n=int(v['signals']),hits=int(v['wins']),through=stamp(d['data_through_utc']))
    if key=='range':
        f=next(x for x in d['forecasts'] if x['horizonMinutes']==15)
        start,end=stamp(f['forecastMadeUtc']),stamp(f['targetUtc'])
        low,high=float(f['range90']['low']),float(f['range90']['high'])
        if end<=now: raise Expired()
        if not (start<=now<end and end-start==900 and 0<low<high<1e9):
            raise ValueError()
        return dict(low=low,high=high,start=start,end=end)
    row=next(x for x in d['markets'] if x['horizon']=='15m')
    end=stamp(row['window_end'])
    if d.get('stale') or end<=now: raise Expired()
    if not end-900<=now<end:
        raise ValueError()
    call=row.get('call')
    if call and not end-900<=stamp(call['at'])<=now:
        raise ValueError()
    chance=call.get('chance') if call else None
    if type(chance) not in (int,float) or not 0<=chance<=1:
        chance=None
    return dict(signal={'up':1,'down':0}[call['side']] if call else None,end=end,
                chance=chance,at=stamp(call['at']) if call else None)


class Expired(ValueError):
    pass


def failure(key,exc,now,attempt,interval):
    delay=min(interval,5*2**min(attempt,6))
    if isinstance(exc,httpx.HTTPStatusError):
        code=exc.response.status_code
        reason=f'HTTP {code}'
        if code in (401,403,429):
            delay=max(interval,60)
        retry=exc.response.headers.get('retry-after','')
        if retry.isdigit() and len(retry)<9:
            delay=max(delay,int(retry))
    elif isinstance(exc,Expired):
        reason='Lectura vencida'
    elif isinstance(exc,httpx.TimeoutException):
        reason='Tiempo de espera agotado'
    elif isinstance(exc,httpx.RequestError):
        reason='Error de red'
    else:
        reason='Formato o intervalo inválido'
    old=external.get(key,{})
    valid=old.get('status')=='ok' and now<old.get('end',old.get('received',0)+600)
    item=old.copy() if valid else dict(status='expired' if isinstance(exc,Expired) else 'offline')
    item.update(received=old.get('received'),error=reason,retry=now+delay)
    external[key]=item
    log.warning('V9 external %s %s %s field=%s retry=%ss',key,reason,type(exc).__name__,
                str(exc)[:48] if isinstance(exc,KeyError) else '-',delay)
    return delay


async def feed(key,url,interval):
    headers={}
    if key=='terry':
        token=os.environ.get('TERRYCALLS_API_KEY')
        if not token:
            external[key]=dict(status='key')
            return
        headers['X-API-Key']=token
    attempt=0
    async with httpx.AsyncClient(timeout=9) as client:
        while True:
            try:
                res=await client.get(url,headers=headers)
                res.raise_for_status()
                now=time.time()
                reading=parse(key,res.json(),now)
                external[key]=dict(status='ok',received=now,**reading)
                delay=interval
                attempt=0
                if key in ('range','terry'):
                    try:
                        from .v13_reference import record
                        await asyncio.to_thread(record,key,reading,now)
                    except Exception:
                        log.exception('V13 reference recording')
            except Exception as exc:
                delay=failure(key,exc,time.time(),attempt,interval)
                attempt+=1
            await asyncio.sleep(delay)


@router.on_event('startup')
async def start():
    for job in (monitor(),feed('range','https://btcforecaster.com/api/v1/forecast?horizon=15m',60),
                feed('degen','https://degenhedge.com/api/record',300),
                feed('terry','https://terrycalls.com/api/v2/calls?horizon=15m',30)):
        tasks.append(asyncio.create_task(job))


@router.on_event('shutdown')
async def stop():
    for task in tasks:
        task.cancel()
    await asyncio.gather(*tasks,return_exceptions=True)
    tasks.clear()


@router.get('/status')
def status(response:Response):
    response.headers['Cache-Control']='no-store'
    return dict(server=time.time(),external=external,**state)

# Independent BTC observer; no changes to V9 scoring or storage.
from .next_cycle import router as next_cycle_router
router.include_router(next_cycle_router)
from .pro_views import router as pro_views_router
router.include_router(pro_views_router)
