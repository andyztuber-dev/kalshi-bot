"""Isolated BTC/USD +180s research. No orders or writes to prior engines."""
import asyncio
import json
import logging
import math
import sqlite3
import time
from collections import deque
from contextlib import closing
from statistics import mean
import aiohttp
import httpx
from . import ROOT, v12, history_panel as hp, v11_features as micro
from .global_feed import feeds, stream
from .v11_context import deep

FILE=ROOT/'v13.sqlite3'
CACHE=ROOT/'pro-v13.json'
log=logging.getLogger(__name__)


def init(db):
    db.executescript("""
      CREATE TABLE IF NOT EXISTS marks(t INTEGER PRIMARY KEY,delay INTEGER,made REAL,data TEXT,
        CHECK(t%900=0 AND delay=180 AND made>=t+180 AND made<t+181));
      CREATE TABLE IF NOT EXISTS outcomes(t INTEGER PRIMARY KEY, ref REAL, final REAL, checked REAL);
      CREATE TABLE IF NOT EXISTS entries(t INTEGER PRIMARY KEY,ts REAL,price REAL);
    """)


def select(samples):
    """Test optional factors on a later slice within the training block only."""
    if len(samples)<v12.MIN:
        return None
    import numpy as np
    from sklearn.pipeline import make_pipeline
    from sklearn.preprocessing import StandardScaler
    from sklearn.linear_model import LogisticRegression
    x,y=map(np.asarray,zip(*samples))
    stop=int(.7*len(y))
    cut=int(.7*stop)
    if len(set(y[:cut]))<2:
        return None
    def loss(columns):
        model=make_pipeline(StandardScaler(),LogisticRegression(C=.15))
        model.fit(x[:cut,columns],y[:cut])
        p=model.predict_proba(x[cut:stop,columns])[:,1]
        return float(np.mean((p-y[cut:stop])**2))
    # Seven V12 terms, twelve optional factors and twelve presence flags,
    # followed by adjusted motor scores and presence flags.
    cols=list(range(7))+list(range(31,x.shape[1]))
    baseline=loss(cols)
    chosen=[]
    for j in range(12):
        extra=[7+j,19+j]
        if loss(cols+extra)+.001<baseline:
            chosen+=extra
    if chosen and loss(cols+chosen)<baseline:
        cols+=chosen
    model=v12.fit([(list(a[cols]),int(b)) for a,b in zip(x,y)])
    return (*model,cols) if model else None


def fit(t):
    with closing(hp.reader(FILE)) as db:
        rows=db.execute("""SELECT json_extract(data,'$.x'),final>ref FROM marks JOIN outcomes USING(t)
            WHERE checked<=? AND t+900<=? AND json_extract(data,'$.ref')=ref
            AND json_extract(data,'$.x') IS NOT NULL ORDER BY t DESC LIMIT 3000""",(t,t))
        samples=[(json.loads(x),y) for x,y in rows][::-1]
    return len(samples),select(samples)


def shared(ref,price,votes):
    values=[votes[k] for k in v12.POOL if k in votes and
            type(votes[k]) in (float,int) and 0<=votes[k]<=1]
    if len(values)<4 or not all(type(p) in (int,float) and 0<p<1e12 for p in (ref,price)):
        return None
    return [math.tanh(1000*math.log(price/ref)),mean(values),
            mean(int(p>=.5) for p in values)]


def transfer(t):
    from . import delayed
    samples=[]
    with closing(hp.reader(ROOT/'journal.sqlite3')) as db:
        # PRO persists later, but adjust() uses only candles ending by +180.
        # Never use selectors, later calls or the outcome as predictors.
        for r in reversed(delayed.records(db,3,t,start=t-3000*900,end=t)):
            if r['y'] is None or r['t']+900>t or not 180<=r['made']-r['t']<225:
                continue
            x=shared(r['ref'],r.get('observed'),r.get('scores') or {})
            if x and 0<r['final']<1e12:
                samples.append((x,r['y']))
    n=len(samples)
    hold=max(30,n//5)
    if n-hold<v12.MIN:
        return n,None
    model=v12.fit(samples[:-hold])
    if not model:
        return n,None
    base,cal=model
    x,y=zip(*samples[-hold:])
    p=cal.predict_proba(base.decision_function(x).reshape(-1,1))[:,1]
    if min(y)==max(y) or not mean(float(a-b)**2 for a,b in zip(p,y))<.25:
        return n,None
    return n,(base,cal,None)


def training(t):
    n,model=fit(t)
    if model is not None:
        return n,model,0
    try:
        count,model=transfer(t)
    except (sqlite3.Error,ValueError,TypeError,KeyError,AttributeError,ArithmeticError):
        log.exception('V13 historical transfer unavailable')
        count,model=0,None
    return n,model,count


async def prepare(t):
    n,model,count=await asyncio.to_thread(training,t)
    prior=await asyncio.to_thread(v12.historical,t)
    async with httpx.AsyncClient(timeout=5) as client:
        while time.time()<t+179:
            try:
                src=await asyncio.to_thread(v12.read_inputs,t,time.time())
                if src and len(src[1])>=4:
                    bars,_=await v12.cb.minutes(client,t,61)
                    if len(bars)==61 and bars[-1][4]==src[0]:
                        sigma=math.sqrt(sum(math.log(b[4]/a[4])**2 for a,b in zip(bars,bars[1:]))/3600)
                        if sigma:
                            return (*src,sigma,prior,n,model,count)
            except Exception:
                log.exception('V13 opening')
            await asyncio.sleep(8)


def dynamics(prices):
    # Scalar Kalman filter on log prices and a two-state Markov chain
    # with independent Beta(1,1) priors on transition probabilities.
    z=[math.log(p) for p in prices]
    moves=[b-a for a,b in zip(z,z[1:])]
    variance=max(1e-14,mean(x*x for x in moves))
    state,cov=z[0],variance
    for obs in z[1:]:
        cov+=variance*.08
        gain=cov/(cov+variance)
        state+=gain*(obs-state)
        cov*=1-gain
    signs=[int(x>0) for x in moves if x]
    counts=[[1,1],[1,1]]
    for i,j in zip(signs,signs[1:]):
        counts[i][j]+=1
    a,b=counts[signs[-1]] if signs else (1,1)
    p=b/(a+b)
    entropy=-sum(q*math.log2(q) for q in (p,1-p))
    return dict(kalman=math.tanh((z[-1]-state)/math.sqrt(variance)),markov=2*p-1,entropy=entropy)


def decide(t,s,tape,points,markets,prepared):
    cut=t+180
    row=dict(signal=None,status='Datos insuficientes',price=s.get('price'),venues=s.get('venues',0))
    if not prepared or not 0<cut-s['time']<=.35:
        return dict(row,reason='Falta apertura verificada o lectura reciente')
    ref,raw,sigma,prior,n,model=prepared[:6]
    row.update(ref=ref,n=n)
    tape=[p for p in tape if p[0]<cut]
    data=v12.features(s,ref,raw,sigma,tape,180,prior)
    if not data:
        return dict(row,reason=', '.join(v12.missing(s,ref,raw,sigma,tape)))
    extra=micro.analyze(points,markets,cut,[])
    if 'factors' not in extra:
        return dict(row,reason=extra['reason'])
    f,detail=extra['factors'],extra['detail']
    series=[p['mids']['Coinbase'] for p in points if t<=p['n']<cut and 'Coinbase' in p['mids']]
    if len(series)<300:
        return dict(row,reason='Huecos en los tres minutos de Coinbase')
    temporal=dynamics(series)
    refill=detail['bid']+detail['ask']
    ice=(detail['bid']-detail['ask'])/max(.001,refill)
    oi=s.get('oi')
    old=next((p['oi'] for p in points if t<=p['n']<t+10 and p['oi']),None)
    oi_move=math.tanh(100*(oi/old-1)) if old and oi else None
    factors={k:f[k] for k in ('lead','absorb','cascade','regime','ofi','depth','fleeting')}
    factors.update(refill=ice,oi=oi_move,**temporal)
    # Missing optional factors have a separate availability mask.
    x=data['x']+[v or 0. for v in factors.values()]+[int(v is not None) for v in factors.values()]
    for k in v12.POOL:
        x.extend([2*data['votes'].get(k,.5)-1,int(k in raw)])
    row.update(x=x,votes=data['votes'],factors=factors,leader=detail['leader'],deep=detail['deep'],
               status='En aprendizaje',cvd=s['cvd'],oi=oi,liq=s['liq'],big=s['big'])
    if model is None:
        if n>=v12.MIN:
            row['reason']='Calibración pendiente de validación'
        return row
    base,cal,cols=model
    row['source']='PRO 3' if cols is None else 'V13'
    row['selected']=[]
    if cols is None:
        x=shared(ref,s['price'],data['votes'])
        if not x:
            return dict(row,status='Datos insuficientes')
    else:
        row['selected']=[k for j,k in enumerate(factors) if 7+j in cols]
        x=[x[i] for i in cols]
    p=float(cal.predict_proba([[base.decision_function([x])[0]]])[0,1])
    status,signal=v12.classify(p)
    votes=list(data['votes'].values())
    support=sum(int(q>=.5)==signal for q in votes)
    direction=1 if signal else -1
    veto=None
    if signal is not None:
        if 'entropy' in row['selected'] and temporal['entropy']>.995 and abs(data['x'][5])<.25:
            veto='Alta incertidumbre cerca de la apertura'
        elif support*3<2*len(votes):
            veto='Sin consenso de dos tercios'
        elif direction*data['moves']['60']<-.75 and direction*data['x'][1]<0:
            veto='Retroceso y flujo adverso'
        elif 'ofi' in row['selected'] and direction*(f['ofi'] or 0)<-.6 and direction*data['x'][0]<-.2:
            veto='Libro y flujo de órdenes contradictorios'
    return dict(row,p=p,signal=None if veto else signal,status='Sin señal' if veto else status,reason=veto)


def save(db,t,made,row):
    if not t+180<=made<t+181:
        return False
    with db:
        return db.execute('INSERT OR IGNORE INTO marks VALUES(?,180,?,?)',
                          (t,made,json.dumps(row,allow_nan=False))).rowcount==1


def report(db,now):
    rows=[]
    for t,made,raw,final,entry in db.execute("""SELECT t,made,data,final,price FROM marks
           LEFT JOIN outcomes USING(t) LEFT JOIN entries USING(t) ORDER BY t DESC"""):
        d=json.loads(raw)
        y=int(final>d['ref']) if final and d.get('ref') else None
        rows.append(dict(t=t,ms=round((made-t-180)*1000),final=final,y=y,entry=entry,**d))
    if rows:
        for name,path,query in [
            ('pro','journal.sqlite3','SELECT t,data FROM delayed_calls WHERE delay=3 AND t>=?'),
            ('v12','v12.sqlite3','SELECT t,data FROM marks WHERE delay=169 AND t>=?')]:
            try:
                with closing(hp.reader(ROOT/path)) as src:
                    peers={t:json.loads(raw) for t,raw in src.execute(query,(rows[-1]['t'],))}
                for r in rows:
                    d=peers.get(r['t'])
                    if not d or not r.get('ref') or d.get('ref')!=r['ref']:
                        continue
                    if name=='pro':
                        p=d.get('picks',{}).get('weighted',{}).get('score')
                        r[name]=int(p>=.5) if p is not None else None
                    else:
                        r[name]=d.get('signal')
            except sqlite3.Error:
                log.exception('V13 comparison')
    closed=[r for r in rows if r['y'] is not None and r['signal'] is not None]
    pairs={}
    for k in ('pro','v12'):
        both=[r for r in closed if r.get(k) is not None]
        pairs[k]=[len(both),sum(r['signal']==r['y'] for r in both),sum(r[k]==r['y'] for r in both)]
    hours={}
    for r in closed:
        h=hp.local(r['t']).strftime('%H')
        scores=hours.setdefault(h,[0,0])
        scores[0]+=int(r['signal']==r['y'])
        scores[1]+=1
    pnl=[100*(1 if r['signal'] else -1)*(r['final']/r['entry']-1) for r in closed if r['entry']]
    return dict(history=rows[:96],hours=hours,pairs=pairs,pnl=sum(pnl),trades=len(pnl),
                hits=sum(r['signal']==r['y'] for r in closed),total=len(closed))


async def run():
    ROOT.mkdir(exist_ok=True,parents=True)
    markets={k:micro.Sensor() for k in feeds}
    points,tape=deque(maxlen=1820),deque(maxlen=12000)
    slot=sent=last=checked=0
    previous=task=None
    with closing(sqlite3.connect(FILE)) as db:
        init(db)
        async with aiohttp.ClientSession() as session:
            jobs=[asyncio.create_task(stream(session,k,m)) for k,m in markets.items()]
            jobs.append(asyncio.create_task(deep(session,markets['Bybit'])))
            while True:
                now=time.time()
                t=int(now//900)*900
                if t!=slot:
                    if task: task.cancel()
                    slot=t
                    task=asyncio.create_task(prepare(t))
                    prepared=None
                    sent=db.execute('SELECT made FROM marks WHERE t=?',(t,)).fetchone()
                    entry=False
                if task and task.done():
                    try:
                        prepared=task.result()
                    except Exception:
                        log.exception('V13 preparation')
                    task=None
                if not sent and t+180<=now<t+181 and previous:
                    try:
                        row=decide(t,previous,tape,points,markets,prepared)
                    except Exception:
                        log.exception('V13 decision')
                        row=dict(status='Sin señal',signal=None,reason='Error de cálculo')
                    made=time.time()
                    if save(db,t,made,row):
                        sent=(made,)
                        last=0
                trade=markets['Coinbase'].trade
                if sent and not entry and trade and sent[0]<=trade[2]<=trade[0]<=sent[0]+5:
                    with db:
                        db.execute('INSERT OR IGNORE INTO entries VALUES(?,?,?)',(t,trade[2],trade[1]))
                    entry=True
                previous=v12.observe(markets,now)
                if previous['price']:
                    tape.append((now,previous['price']))
                if not points or int(points[-1]['n']*2)!=int(now*2):
                    points.append(micro.take(markets,now))
                if now-checked>30 and abs(now-t-180)>3:
                    try: v12.settle(db,now)
                    except sqlite3.Error: log.exception('V13 settle')
                    checked=now
                if now-last>=3 and not 178<now-t<180:
                    state=report(db,now)
                    state.update(updated=now,t=t,n=prepared[4] if prepared else None,
                                 proCount=prepared[6] if prepared else None,
                                 source=('PRO 3' if prepared[5][2] is None else 'V13')
                                        if prepared and prepared[5] else None,
                                 venues=previous['venues'],observed=min(900,len(points)//2))
                    tmp=CACHE.with_suffix('.tmp')
                    tmp.write_text(json.dumps(state,allow_nan=False))
                    tmp.replace(CACHE)
                    last=now
                await asyncio.sleep(max(.005,.1-time.time()+now))


if __name__=='__main__':
    asyncio.run(run())
