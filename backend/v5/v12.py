"""Forward-only V12. All source journals are opened read-only."""
import asyncio
import json
import logging
import math
import sqlite3
import time
from collections import deque
from contextlib import closing
from statistics import mean, NormalDist

import aiohttp
import httpx
from backend.btcmarket import coinbase_windows as cb
from . import ROOT, history_panel as hp, quality
from .global_feed import Market, feeds, stream
from .global_btc import snapshot

CUTS = (169, 300, 600, 780)
POOL = ('v6','transformer','tcn','lstm','cat','v5','xgb','hybrid','flow')
SCALES = (.1,.5,1,5,15,30,60,180,300,600,900)
FILE = ROOT/'v12.sqlite3'
CACHE = ROOT/'pro-v12.json'
MIN = 120
log = logging.getLogger(__name__)


def init(db):
    db.executescript("""
    CREATE TABLE IF NOT EXISTS marks(
      t INTEGER, delay INTEGER, made REAL, data TEXT NOT NULL,
      PRIMARY KEY(t,delay), CHECK(delay IN (169,300,600,780)),
      CHECK(t%900=0 AND made>=t+delay AND made<t+delay+1));
    CREATE TABLE IF NOT EXISTS outcomes(t INTEGER PRIMARY KEY, ref REAL, final REAL, checked REAL);
    """)


def save(db,t,d,now,row):
    with db:
        return db.execute('INSERT INTO marks VALUES(?,?,?,?) ON CONFLICT(t,delay) DO NOTHING',
                          (t,d,now,json.dumps(row,allow_nan=False))).rowcount


def read_inputs(t,now):
    with closing(hp.reader(ROOT/'journal.sqlite3')) as src:
        entries=hp.windows(src,t,t+900,now,False,True)[t]
        if not entries:
            return None
        ref=entries.get('v5',next(iter(entries.values())))['reference']
        return ref,{k:entries[k]['probability'] for k in POOL
                    if k in entries and entries[k]['reference']==ref}


def settle(db,now):
    pending=dict(db.execute("""SELECT t,json_extract(data,'$.ref') FROM marks
        WHERE t+900<=? AND t NOT IN (SELECT t FROM outcomes)
        AND json_extract(data,'$.ref') IS NOT NULL GROUP BY t""",(now,)))
    if not pending:
        return
    with closing(hp.reader(ROOT/'journal.sqlite3')) as src, db:
        fixes=quality.verified(src,min(pending),now,now)
        for table in ('calls','recovery_calls'):
            for t,ref,price in src.execute(f"""SELECT t,json_extract(data,'$.reference'),final
                 FROM {table} WHERE t>=? AND checked>=t+900 AND checked<=?""",(min(pending),now)):
                final=fixes.get(t,price)
                if t in pending and ref==pending[t] and final and final>0:
                    db.execute('INSERT OR IGNORE INTO outcomes VALUES(?,?,?,?)',(t,ref,final,now))


def fit(samples):
    if len(samples)<MIN:
        return None
    from sklearn.linear_model import LogisticRegression
    from sklearn.pipeline import make_pipeline
    from sklearn.preprocessing import StandardScaler
    x,y=zip(*samples)
    split=int(.7*len(y))
    if any(min(part.count(0),part.count(1))<5 for part in (y[:split],y[split:])):
        return None
    model=make_pipeline(StandardScaler(),LogisticRegression(C=.15)).fit(x[:split],y[:split])
    calibration=LogisticRegression().fit(model.decision_function(x[split:]).reshape(-1,1),y[split:])
    if calibration.coef_[0,0]<=0:
        return None
    return model,calibration


def train(t):
    with closing(hp.reader(FILE)) as db:
        result={}
        for d in CUTS:
            rows=db.execute("""SELECT json_extract(data,'$.x'), final>ref FROM marks JOIN outcomes USING(t)
                WHERE delay=? AND t+900<=? AND checked<=? AND json_extract(data,'$.ref')=ref
                AND json_extract(data,'$.x') IS NOT NULL ORDER BY t DESC LIMIT 3000""",(d,t,t))
            samples=[(json.loads(x),y) for x,y in rows][::-1]
            result[d]=(len(samples),fit(samples))
        return result


def classify(p):
    confidence=max(p,1-p)
    if confidence<.65:
        return 'Sin señal',None
    return ('Excepcional' if confidence>=.9 else 'Fuerte' if confidence>=.8 else 'Media'),int(p>.5)


def observe(markets,now):
    s=snapshot(markets,now)
    active=[m for k,m in markets.items() if k!='Bybit futures' and s['live'][k]['ok']]
    rows=[r for m in active for r in reversed(m.rows) if now-60<=r[0]<=now]
    net,vol,big,_,depth=[sum(r[i] for r in rows) for i in range(1,6)]
    liq=sum(r[4] for r in markets['Bybit futures'].rows if now-60<=r[0]<=now)
    s.update(cvd=net,volume=vol,big=big,depth=depth,liq=liq,
             buyers=50*(1+net/vol) if vol else None)
    return s


def features(s,ref,raw,sigma,tape,delay):
    price=s['price']
    if not price or not ref or not sigma or len(raw)<4 or s['venues']<3 or not s['volume']:
        return {}
    remaining=900-delay
    z=math.log(price/ref)/(sigma*math.sqrt(remaining))
    normal=NormalDist()
    votes={k:normal.cdf(z+normal.inv_cdf(max(.001,min(.999,p)))*math.sqrt(remaining/900))
           for k,p in raw.items()}
    moves={}
    i=len(tape)-1
    for w in SCALES:
        target=s['time']-w
        while i>=0 and tape[i][0]>target:
            i-=1
        if i>=0 and target-tape[i][0]<max(.2,w*.025):
            moves[str(w)]=math.tanh(math.log(price/tape[i][1])/(sigma*math.sqrt(w)))
    if '60' not in moves or '900' not in moves:
        return {}
    v=s['volume']
    h=s['heat']
    market=s['book']
    flow=(s['cvd']+.25*s['big'])/v
    liquidity=(sum(h[:4])-sum(h[4:]))/max(.001,sum(h))+math.tanh((s['depth']+s['liq'])/v)
    ai=mean(2*p-1 for p in votes.values())
    trend=mean(moves.values())
    reversal=-math.copysign(1,z)*max(0,-math.copysign(1,z)*moves['60'])
    return dict(x=[market,flow,liquidity,ai,trend,z,reversal],moves=moves,votes=votes)


def decision(s,ref,raw,sigma,tape,d,trained):
    n,model=trained
    row=dict(ref=ref,market=s,raw=raw,n=n,status='Datos insuficientes',signal=None)
    data=features(s,ref,raw,sigma,tape,d)
    if not data:
        return row
    row.update(data,status='En aprendizaje')
    if model:
        base,cal=model
        score=base.decision_function([data['x']])[0]
        p=float(cal.predict_proba([[score]])[0,1])
        status,signal=classify(p)
        row.update(p=p,status=status,signal=signal)
    return row


async def prepare(t):
    trained=await asyncio.to_thread(train,t)
    async with httpx.AsyncClient(timeout=6) as client:
        while time.time()<t+780:
            try:
                source=await asyncio.to_thread(read_inputs,t,time.time())
                if source and len(source[1])>=4:
                    bars,_=await cb.minutes(client,t,61)
                    if len(bars)==61 and bars[-1][4]==source[0]:
                        sigma=math.sqrt(sum(math.log(b[4]/a[4])**2 for a,b in zip(bars,bars[1:]))/3600)
                        return (*source,sigma,trained)
            except Exception:
                log.exception('V12 opening')
            await asyncio.sleep(12)


def publish(data):
    tmp=CACHE.with_suffix('.tmp')
    tmp.write_text(json.dumps(data,allow_nan=False))
    tmp.replace(CACHE)


async def run():
    ROOT.mkdir(parents=True,exist_ok=True)
    markets={k:Market() for k in feeds}
    tape=deque(maxlen=12000)
    slot=last=checked=0
    pending=None
    with closing(sqlite3.connect(FILE)) as db:
        init(db)
        async with aiohttp.ClientSession() as session:
            jobs=[asyncio.create_task(stream(session,k,m)) for k,m in markets.items()]
            while True:
                now=time.time()
                t=int(now//900)*900
                if t!=slot:
                    if pending:
                        pending.cancel()
                    pending=asyncio.create_task(prepare(t))
                    slot=t
                    ref,sigma,raw=None,None,{}
                    models={d:(0,None) for d in CUTS}
                    marks={d:json.loads(data) for d,data in db.execute('SELECT delay,data FROM marks WHERE t=?',(t,))}
                    previous=None
                if pending and pending.done():
                    ready=pending.result()
                    if ready:
                        ref,raw,sigma,models=ready
                    pending=None
                for d in CUTS:
                    if d not in marks and t+d<=now<t+d+1:
                        if previous and 0<t+d-previous['time']<.35:
                            row=decision(previous,ref,raw,sigma,list(tape),d,models[d])
                        else:
                            row=dict(status='Sin captura',signal=None)
                        made=time.time()
                        if made<t+d+1 and save(db,t,d,made,row):
                            marks[d]=row
                s=observe(markets,now)
                previous=s
                if s['price']:
                    tape.append((now,s['price']))
                if now-last>=.9:
                    chart={int(ts):p for ts,p in tape if ts>=t}
                    publish(dict(updated=now,t=t,ref=ref,raw=raw,market=s,marks=marks,
                                 chart=list(chart.items()),counts={d:n for d,(n,_) in models.items()}))
                    last=now
                if now-checked>30 and min(abs(now-t-d) for d in CUTS)>5:
                    try:
                        settle(db,now)
                    except sqlite3.Error:
                        log.exception('V12 settlement')
                    checked=now
                await asyncio.sleep(max(.005,.1-(time.time()-now)))


if __name__=='__main__':
    asyncio.run(run())
