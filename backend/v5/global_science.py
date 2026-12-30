"""Prospective challenger. One immutable record per horizon and UTC opening."""
import json
import logging
import math
import sqlite3
import statistics
import time
from contextlib import closing
from statistics import NormalDist

from . import ROOT
from .global_feed import WINDOW

FILE=ROOT/'global-science-v1.sqlite3'
MINIMUM=160
models={}


def measure(points,t,period,d):
    valid=[s for s in points if t-WINDOW<=s['time']<t and s['price'] and s['venues']>=2]
    # Regular ten-second endpoints; do not bridge missing or stale observations.
    bins={int(s['time']-t)//10:s['price'] for s in valid}
    returns=[math.log(bins[i]/bins[i-1]) for i in range(-105,0)
             if i in bins and i-1 in bins]
    if len(returns)<85 or -1 not in bins:
        return None
    variance=statistics.pvariance(returns)
    if variance<1e-16:
        return None
    ew=variance
    for v in returns:
        ew=.94*ew+.06*v*v
    sigma=math.sqrt(ew*period/10)
    # Diffusion of log price with drift shrunk towards zero.
    drift=.1*statistics.mean(returns)*period/10
    diffusion=NormalDist().cdf(drift/sigma)
    counts=[sum((v>0)-(v<0)==i for v in returns) for i in (-1,0,1)]
    entropy=-sum(c/len(returns)*math.log(c/len(returns),3) for c in counts if c)
    wide=[math.log(bins[i]/bins[i-6]) for i in range(-100,0) if i in bins and i-6 in bins]
    ratio=statistics.pvariance(wide)/(6*variance)
    volume=max(.001,d['volume'])
    features=[d['index'],d['cvd']/volume,d['large']/volume,d['book'],d['liquidity'],
              d['momentum'],d['acceleration'],d['depth']/volume,d['liquidations']/volume,
              d['oiChange'] or 0,d['rate'] or 0,d['dispersion'] or 0,d['venues'],
              math.log(volume),entropy,ratio,sigma,diffusion]
    if not all(math.isfinite(f) for f in features):
        return None
    return dict(x=features,entropy=entropy,ratio=ratio,sigma=sigma,diffusion=diffusion)


def train(samples):
    # Fit and calibrate on disjoint chronological blocks. Never shuffle outcomes.
    if len(samples)<MINIMUM:
        return None
    import numpy as np
    from sklearn.linear_model import LogisticRegression
    from sklearn.pipeline import make_pipeline
    from sklearn.preprocessing import StandardScaler
    x=np.asarray([s[0] for s in samples])
    y=np.asarray([s[1] for s in samples])
    split=int(.75*len(samples))
    if any(len(set(part))<2 for part in (y[:split],y[split:])):
        return None
    model=make_pipeline(StandardScaler(),LogisticRegression(C=.03,max_iter=300))
    model.fit(x[:split],y[:split])
    raw=model.decision_function(x[split:]).reshape(-1,1)
    platt=LogisticRegression(C=.5).fit(raw,y[split:])
    return model,platt


def predict(model,x):
    classifier,calibrator=model
    raw=classifier.decision_function([x]).reshape(-1,1)
    return float(calibrator.predict_proba(raw)[0,1])


def open_db():
    db=sqlite3.connect(FILE,timeout=.25)
    db.execute('CREATE TABLE IF NOT EXISTS runs(period INTEGER,t INTEGER,made REAL,data TEXT,PRIMARY KEY(period,t))')
    return db


def save(points,t,period,data):
    if data.get('signal') is None:
        return
    try:
        row=measure(points,t,period,data)
        if not row:
            return
        entry=models.get(period)
        row.update(ai=None,n=0)
        if entry and entry['asof']<t and entry['fit'] is not None:
            row.update(ai=predict(entry['fit'],row['x']),n=entry['n'],asof=entry['asof'])
        made=time.time()
        if t<=made<t+3:
            with closing(open_db()) as db,db:
                db.execute('INSERT OR IGNORE INTO runs VALUES(?,?,?,?)',
                           (period,t,made,json.dumps(row,allow_nan=False)))
    except Exception:
        logging.exception('V9 scientific forecast skipped')


def report(rows,period,now):
    with closing(open_db()) as db:
        calls={t:json.loads(data) for t,data in db.execute(
            'SELECT t,data FROM runs WHERE period=? AND made<=? AND t>=?',
            (period,now,now-30*86400))}
    samples=[]
    metrics={k:dict(n=0,hits=0,base=0,brier=0.) for k in ('diffusion','ai')}
    for r in sorted(rows,key=lambda row:row['t']):
        t=r['t']
        call=calls.get(t)
        if not call:
            continue
        r['science']={k:v for k,v in call.items() if k!='x'}
        y=r['actual']
        if y is None or t+period>now or r['signal'] is None:
            continue
        samples.append((call['x'],y,t))
        for k,m in metrics.items():
            p=call[k]
            if p is None:
                continue
            m['n']+=1
            m['hits']+=int((p>=.5)==y)
            m['base']+=int(r['signal']==y)
            m['brier']+=(p-y)**2
    for m in metrics.values():
        m['brier']=m['brier']/m['n'] if m['n'] else None
    samples=samples[-640:]
    key=tuple((t,y) for _,y,t in samples)
    if models.get(period,{}).get('key')!=key:
        models[period]=dict(key=key,n=len(samples),asof=now,fit=train(samples))
    return dict(metrics=metrics,minimum=MINIMUM,n=len(samples),ready=models[period]['fit'] is not None)
