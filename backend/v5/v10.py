"""Read-only consumers, append-only V10 decisions. No trading credentials."""
import json
import math
import multiprocessing
import os
import sqlite3
import time
from concurrent.futures import ProcessPoolExecutor
from contextlib import closing
from statistics import mean

from . import ROOT, STEP

FILE=ROOT/'pro-v10.sqlite3'
CACHE=ROOT/'pro-v10.json'
LIMIT=18
# Models that normally issue each quarter. Optional trials and selectors are also
# included if published by the freeze. Delayed calls never enter the opening.
CORE=set('v5 hybrid cat mix xgb pressure three four blend adaptive hybrid_adaptive tcn lstm flow v6 transformer v6_bal transformer_bal regime_candidate v7 original weighted historical v8'.split())
GROUPS={
    'base':'v5 hybrid cat mix backup',
    'trial':'xgb pressure depth three four five blend',
    'sequence':'adaptive hybrid_adaptive tcn lstm flow',
    'attention':'v6 transformer v6_bal transformer_bal regime_candidate price_score attention_score joint15',
    'selector':'original historical weighted v7 v7_test',
    'micro':'v8 v8_cat v8_log',
    'global':'global diffusion ai'
}
FAMILY={k:g for g,names in GROUPS.items() for k in names.split()}


def market(t,now):
    from .history_panel import reader
    with closing(reader(ROOT/'global-btc-v1.sqlite3')) as db:
        r=db.execute('SELECT data FROM forecasts WHERE period=? AND t=? AND made BETWEEN ? AND ?',
                     (STEP,t,t,min(t+2,now))).fetchone()
    if not r:
        return None,'Esperando V9 Global'
    d=json.loads(r[0])
    if d.get('signal') is None:
        return None,'V9 Global sin cobertura suficiente'
    if d.get('venues')!=6:
        return None,f"Solo {d.get('venues',0)}/6 bolsas en el corte"
    science={}
    if (ROOT/'global-science-v1.sqlite3').exists():
        with closing(reader(ROOT/'global-science-v1.sqlite3')) as db:
            row=db.execute('SELECT data FROM runs WHERE period=? AND t=? AND made BETWEEN ? AND ?',
                           (STEP,t,t,min(t+3,now))).fetchone()
            if row:
                science=json.loads(row[0])
    return (d,science),None


def sources(t,now):
    from . import history_panel as hp
    with closing(hp.reader(ROOT/'journal.sqlite3')) as db:
        c=db.execute('SELECT data,final,made FROM calls WHERE t=?',(t,)).fetchone()
        if not c or c['final'] is not None or not t<=c['made']<=now:
            return None,{}
        ref=json.loads(c['data']).get('reference')
        if not ref or ref<=0:
            return None,{}
        signals=hp.windows(db,t,t+STEP,now,True,True)[t]
        scores={k:v['probability'] for k,v in signals.items() if v['reference']==ref}
        for table in ('v6_calls','microstructure_calls'):
            r=db.execute(f'SELECT * FROM {table} WHERE t=? AND reference=? AND made BETWEEN ? AND ?',
                         (t,ref,t,now)).fetchone()
            if not r:
                continue
            a=json.loads(r['data'])
            if table=='v6_calls':
                scores.update(price_score=a.get('price_score'),attention_score=a.get('attention_score'),
                              joint15=(a.get('joint_scores') or {}).get('15'))
            else:
                scores.update(v8=r['score'],v8_cat=a.get('catboost'),v8_log=a.get('logistic'))
    return ref,{k:v for k,v in scores.items() if isinstance(v,(int,float)) and 0<=v<=1}


def vector(d,s):
    v=max(.001,d['volume'])
    return [math.tanh(d['index']*3),d['book'],d['liquidity'],d['cvd']/v,
            d['large']/v,math.tanh(d['depth']/v),math.tanh(d['liquidations']/v),
            math.tanh(500*d['momentum']),math.tanh(1000*d['acceleration']),
            math.tanh(100*(d['oiChange'] or 0)),math.tanh(1000*(d['rate'] or 0)),
            2*s.get('diffusion',.5)-1,2*(s.get('ai') if s.get('ai') is not None else .5)-1,
            s.get('entropy',1)-1,math.tanh(s.get('ratio',1)-1),
            math.tanh(100*s.get('sigma',0)),math.tanh((d['dispersion'] or 0)/20)]


def features(base,x):
    # Keep information about agreement and the individual model's margin.
    b=math.tanh((base-.5)*10)
    return [1.,b,*x,b*x[13],b*x[14],b*x[15],b*x[16]]


def logistic(z):
    return 1/(1+math.exp(-max(-20,min(20,z))))


def dot(a,b):
    return sum(i*j for i,j in zip(a,b))


def fit(history):
    # One regularized online logistic model per opening engine, trained only
    # between openings from closed V10 records, in chronological order.
    weights={}
    for row in history:
        if row.get('y') is None or not row.get('scores'):
            continue
        for k,p in row['scores'].items():
            f=features(p,row['x'])
            w,n=weights.get(k,([0.]*len(f),0))
            err=row['y']-logistic(dot(w,f))
            weights[k]=([.998*a+.06*err*b for a,b in zip(w,f)],n+1)
    return weights


def shard(items,x):
    out={}
    for k,p,params in items:
        b=math.tanh((p-.5)*10)
        flow=.40*x[0]+.12*x[3]+.08*x[1]+.08*x[2]+.06*x[4]+.04*x[5]+.04*x[6]+.06*x[7]+.04*x[8]+.04*x[9]*x[7]-.04*x[10]
        # Attenuate momentum in a noisy or mean-reverting regime.
        market=.7*flow+.12*x[11]+.12*x[12]+.06*x[7]*x[14]
        quality=1/(1+.5*x[15]+.25*x[16])
        margin=.65*b+.35*quality*market
        w,n=params
        if n>=80:
            margin=.75*margin+.25*(2*logistic(dot(w,features(p,x)))-1)
        out[k]=margin
    return out,os.getpid()


def run_parallel(pool,scores,x,weights):
    items=[(k,p,weights.get(k,([],0))) for k,p in sorted(scores.items())]
    tasks=[pool.submit(shard,items[i::2],x) for i in range(2)]
    result={}
    workers=set()
    for task in tasks:
        margins,pid=task.result(timeout=1)
        result.update(margins)
        workers.add(pid)
    return result,len(workers)


def consensus(margins):
    groups={}
    for k,z in margins.items():
        groups.setdefault(FAMILY.get(k,k),[]).append(z)
    z=mean(mean(group) for group in groups.values())
    return int(z>0) if z else None


def init(db):
    db.execute('CREATE TABLE IF NOT EXISTS calls(t INTEGER PRIMARY KEY CHECK(t%900=0),made REAL,data TEXT)')


def put(db,t,now,d):
    if not t<=now<t+STEP or (d.get('signal') is not None and now>t+LIMIT):
        return False
    with db:
        return db.execute('INSERT OR IGNORE INTO calls VALUES(?,?,?)',
                          (t,now,json.dumps(d,allow_nan=False))).rowcount==1


def history(db,now):
    from . import history_panel as hp, quality, microstructure
    start=int((now-30*86400)//STEP)*STEP
    rows=[dict(t=t,made=m,**json.loads(d)) for t,m,d in db.execute(
        'SELECT t,made,data FROM calls WHERE t>=? AND made<=? ORDER BY t',(start,now))]
    if not rows:
        return []
    with closing(hp.reader(ROOT/'journal.sqlite3')) as src:
        fixes=quality.verified(src,rows[0]['t'],int(now)+1,now)
        for r in rows:
            r.update(y=None,final=None)
            if not r.get('ref') or r['t']+STEP>now:
                continue
            c=src.execute('''SELECT c.t,c.data,c.final,c.checked,v.final vf,v.checked vc
                FROM calls c LEFT JOIN v6_calls v ON c.t=v.t WHERE c.t=?''',(r['t'],)).fetchone()
            if c and json.loads(c['data']).get('reference')==r['ref']:
                price=microstructure.actual(c,now,fixes)
                if price:
                    r.update(y=int(price>r['ref']),final=price)
    return rows


def summary(rows):
    pairs={}
    n=hits=skipped=0
    for r in rows:
        if r.get('signal') is None:
            skipped+=1
            continue
        y=r['y']
        if y is None:
            continue
        n+=1
        hits+=int(y==r['signal'])
        for k,p in r['scores'].items():
            a=pairs.setdefault(k,dict(n=0,base=0,globalHits=0,consensus=0))
            a['n']+=1
            a['base']+=int((p>=.5)==y)
            a['globalHits']+=int((r['margins'][k]>=0)==y)
            a['consensus']+=int(r['signal']==y)
    latest=[{k:v for k,v in r.items() if k!='x' and (i==0 or k not in ('scores','margins','missing'))}
            for i,r in enumerate(rows[-96:][::-1])]
    return dict(n=n,hits=hits,skipped=skipped,pairs=pairs,rows=latest,engines=sorted(FAMILY))


def attempt(pool,weights,t,now):
    m,reason=market(t,now)
    if m is None:
        return None,reason
    d,s=m
    ref,scores=sources(t,now)
    if not ref or len(scores)<3:
        return None,'Esperando motores de apertura'
    missing=sorted(CORE-scores.keys())
    # V8 cannot arrive before t+25. Keep it visible in the audit, but
    # never block the 18s opening on it. Preserve the V9 science window.
    if now<t+3 and not s:
        return None,'Esperando análisis V9'
    if now<t+LIMIT-.25 and set(missing)-{'v8'}:
        return None,f'{len(scores)} señales recibidas · esperando el resto'
    start=time.perf_counter()
    scores['global']=.5+.5*math.tanh(d['index']*3)
    for k in ('diffusion','ai'):
        if s.get(k) is not None:
            scores[k]=s[k]
    x=vector(d,s)
    margins,workers=run_parallel(pool,scores,x,weights)
    signal=consensus(margins)
    return dict(signal=signal,reason=None if signal is not None else 'Empate del consenso',
                scores=scores,margins=margins,ref=ref,missing=missing,workers=workers,
                ms=round((time.perf_counter()-start)*1000,3),x=x,venues=d['venues'],
                trained=sum(weights.get(k,([],0))[1]>=80 for k in scores)),None


def serve(db,pool):
    init(db)
    # Start both processes before the latency-sensitive interval.
    run_parallel(pool,{},[0.]*17,{})
    stats=summary([])
    last=last_publish=0
    observed=None
    weights={}
    learned=None
    while True:
        now=time.time()
        t=int(now//STEP)*STEP
        age=now-t
        reason=None
        saved=db.execute('SELECT 1 FROM calls WHERE t=?',(t,)).fetchone()
        if not last or (age>LIMIT and now-last>=30):
            rows=history(db,now)
            stats=summary(rows)
            key=tuple((r['t'],r['y']) for r in rows[-480:])
            if age<STEP-10 and key!=learned:
                weights=fit(rows[-480:])
                learned=key
            last=now
        if not saved and age<LIMIT:
            observed=t
            try:
                result,reason=attempt(pool,weights,t,now)
            except (OSError,sqlite3.Error,ValueError):
                result,reason=None,'Esperando datos de apertura'
            if result and put(db,t,time.time(),result):
                last=last_publish=0
                continue
            if age>=LIMIT-.08:
                put(db,t,time.time(),dict(signal=None,reason=reason or 'Fuera del plazo'))
                last=last_publish=0
                continue
        elif not saved:
            if observed==t:
                put(db,t,now,dict(signal=None,reason='Fuera del plazo de apertura'))
                last=last_publish=0
                continue
            reason='Esperando la próxima apertura'
        if now-last_publish> (.2 if age<LIMIT else 2):
            tmp=CACHE.with_suffix('.tmp')
            tmp.write_text(json.dumps(dict(updated=now,reason=reason,**stats),allow_nan=False))
            tmp.replace(CACHE)
            last_publish=now
        if not saved and age<LIMIT:
            time.sleep(.02 if age>LIMIT-.4 else .1)
        else:
            time.sleep(min(1,max(.001,t+STEP-time.time())))


if __name__=='__main__':
    ROOT.mkdir(parents=True,exist_ok=True)
    with closing(sqlite3.connect(FILE)) as db, ProcessPoolExecutor(
            max_workers=2,mp_context=multiprocessing.get_context('spawn')) as pool:
        serve(db,pool)
