"""Prospective gold journal, joined only to observed Swissquote quarter boundaries."""
import json
import logging
import math
import os
import subprocess
import sys
import time
from datetime import datetime
from zoneinfo import ZoneInfo

CHICAGO=ZoneInfo("America/Chicago")
LOG=logging.getLogger(__name__)

def hour(t):
    return datetime.fromtimestamp(t,CHICAGO).strftime("%H")

def history(db):
    db.execute("""CREATE TABLE IF NOT EXISTS gold_pro(
      t INTEGER PRIMARY KEY, made REAL NOT NULL CHECK(made>=t AND made<t+60),
      scores TEXT NOT NULL, choices TEXT NOT NULL)""")
    rows=db.execute("""SELECT s.t,s.made,s.hybrid,s.empirical,a.price ref,b.price final,
        p.scores,p.choices,p.made pro_made FROM signals s JOIN refs a ON a.t=s.t
        LEFT JOIN refs b ON b.t=s.t+900 LEFT JOIN gold_pro p ON p.t=s.t ORDER BY s.t DESC""")
    return [dict(t=r['t'],hour=hour(r['t']),ref=r['ref'],final=r['final'],
                 scores=dict(json.loads(r['scores'] or '{}'),hybrid=r['hybrid'],empirical=r['empirical']),
                 choices=json.loads(r['choices'] or '{}'),made=r['pro_made'] or r['made']) for r in rows]

def select(rows,fit):
    live=rows[0]
    scores={**live['scores'],**fit}
    past=[r for r in rows[1:] if r['final'] is not None and r['t']+900<=live['t']]
    def performance(k):
        results=[(r['hour'],int((r['scores'][k]>=.5)==(r['final']>r['ref'])))
                 for r in past if k in r['scores']]
        h=[v for a,v in results if a==live['hour']]
        recent=[v for _,v in results]
        def rate(a):
            return (sum(a)+2)/(len(a)+4)
        return (rate(h),.7*rate(h)+.2*rate(recent[:20])+.1*rate(recent[:4]),
                sum(h)/len(h) if len(h)>=4 else -1,rate(recent[:20]),len(h))
    rank={k:performance(k) for k in scores}
    weights={k:max(.05,a[3]-.4) for k,a in rank.items()}
    scores['adaptive']=sum(scores[k]*w for k,w in weights.items())/sum(weights.values())
    scores['hybrid_adaptive']=(scores['adaptive']+scores['hybrid'])/2
    for name,keys in [('blend',['v5','hybrid']),('three',['v5','xgb','cat']),
                      ('four',['v5','xgb','cat','hybrid'])]:
        if all(k in scores for k in keys):
            scores[name]=sum(scores[k] for k in keys)/len(keys)
    choices={}
    for name,i in [('hour_selector',0),('weighted_hour',1),('historical_hour',2),('v7',3)]:
        pool=[k for k in rank if rank[k][4]>=4]
        if not pool:
            continue
        def order(k):
            a=rank[k]
            return (.5*a[1]+.5*a[3] if i==3 else a[i],a[4],k)
        pick=max(pool,key=order)
        choices[name]=pick
        scores[name]=scores[pick]
    return scores,choices

def fit_prices(db,t):
    prices=[tuple(r) for r in db.execute('SELECT t,price FROM refs WHERE t BETWEEN ? AND ? ORDER BY t',(t-366*86400,t))]
    if len(prices)<81:
        return {}
    env={k:os.environ[k] for k in ('PATH','PYTHONPATH','VIRTUAL_ENV','LANG','LD_LIBRARY_PATH','HOME') if k in os.environ}
    env.update(OMP_NUM_THREADS='1',OPENBLAS_NUM_THREADS='1',MKL_NUM_THREADS='1')
    try:
        proc=subprocess.run([sys.executable,'-m','backend.gold_fit'],input=json.dumps([prices,t]).encode(),
            stdout=subprocess.PIPE,timeout=max(1,min(36,t+52-time.time())),env=env)
        output=proc.stdout
    except subprocess.TimeoutExpired as exc:
        output=exc.stdout or b''
        LOG.warning('Gold fit timed out')
    for line in reversed(output.splitlines()):
        if line.startswith(b'{'):
            data=json.loads(line)
            return {k:v for k,v in data.items() if math.isfinite(v) and 0<=v<=1}
    return {}

def refresh(db):
    db.execute('CREATE TABLE IF NOT EXISTS gold_v8_inputs(t INTEGER PRIMARY KEY,x TEXT NOT NULL)')
    rows=history(db)
    if rows:
        t=rows[0]['t']
        if t<=time.time()<t+48 and not db.execute('SELECT 1 FROM gold_pro WHERE t=?',(t,)).fetchone():
            try:
                fit=fit_prices(db,t)
            except Exception:
                LOG.exception('Gold fitting unavailable')
                fit={}
            scores,choices=select(rows,fit)
            try:
                score=challenger(db,t)
                if score is not None:
                    scores['v8']=score
            except Exception:
                LOG.exception('Gold quote challenger unavailable')
            made=time.time()
            if t<=made<t+60:
                with db:
                    db.execute('INSERT OR IGNORE INTO gold_pro VALUES(?,?,?,?)',
                               (t,made,json.dumps(scores),json.dumps(choices)))
                rows=history(db)
    models={}
    for r in rows:
        for key,p in r['scores'].items():
            m=models.setdefault(key,dict(n=0,hits=0,hours={},missing=0))
            if r['final'] is None:
                m['missing']+=int(time.time()>=r['t']+960)
                continue
            h=m['hours'].setdefault(r['hour'],dict(n=0,hits=0))
            for s in (m,h):
                s['n']+=1
                s['hits']+=int((p>=.5)==(r['final']>r['ref']))
    return dict(models=models,timezone='America/Chicago',rows=rows[:192],archive=rows,v8Samples=len(training(db,int(time.time()//900)*900)))


def quote_features(db,t):
    """Only completed XAU minutes and spreads before the forecast boundary."""
    bars=db.execute('SELECT t,c FROM bars WHERE t>=? AND t<? ORDER BY t',(t-16*60,t)).fetchall()
    spreads=db.execute('SELECT t,bps FROM gold_spreads WHERE t>=? AND t<? ORDER BY t',(t-16*60,t)).fetchall()
    if len(bars)!=16 or len(spreads)!=16:
        return None
    prices=[r[1] for r in bars]
    moves=[math.log(b/a)*10000 for a,b in zip(prices,prices[1:])]
    width=[r[1] for r in spreads]
    return [sum(moves[-n:]) for n in (1,3,5,15)]+[
        math.sqrt(sum(v*v for v in moves)/15),width[-1],sum(width)/16,
        sum(1 if v>0 else -1 if v<0 else 0 for v in moves)/15]


def challenger(db,t):
    """Independent gold challenger. Never included in the selector weights."""
    db.execute('CREATE TABLE IF NOT EXISTS gold_v8_inputs(t INTEGER PRIMARY KEY,x TEXT NOT NULL)')
    x=quote_features(db,t)
    if x is None:
        return None
    with db:
        db.execute('INSERT OR IGNORE INTO gold_v8_inputs VALUES(?,?)',(t,json.dumps(x)))
    samples=training(db,t)
    if len(samples)<240:
        return None
    # Distance weighted analogue forecast, with per-feature historical scales.
    vectors=[(json.loads(r[0]),r[1]) for r in samples]
    scale=[]
    for i in range(len(x)):
        mean=sum(v[i] for v,_ in vectors)/len(vectors)
        scale.append(max(.01,math.sqrt(sum((v[i]-mean)**2 for v,_ in vectors)/len(vectors))))
    nearest=sorted((sum(((a-b)/s)**2 for a,b,s in zip(x,v,scale)),y) for v,y in vectors)[:40]
    weights=[(1/(1+d),y) for d,y in nearest]
    return (1+sum(w*y for w,y in weights))/(2+sum(w for w,_ in weights))


def training(db,t):
    return db.execute("""SELECT v.x,b.price>a.price FROM gold_v8_inputs v
        JOIN refs a ON a.t=v.t JOIN refs b ON b.t=v.t+900
        WHERE b.t<=? ORDER BY v.t DESC LIMIT 4096""",(t,)).fetchall()
