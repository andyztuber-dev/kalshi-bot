"""Independent prospective BTC experiment. Never writes the production journal."""
import asyncio
import json
import math
import sqlite3
import statistics
import time
from collections import deque
from contextlib import closing

import aiohttp
from . import ROOT, STEP, global_science
from .global_feed import Market, WINDOW, feeds, stream

FILE=ROOT/'global-btc-v1.sqlite3'
CACHE=ROOT/'global-btc-v1.json'


def snapshot(markets,now):
    heat=[0.]*8
    books=[]
    prices=[]
    live={}
    for name,m in markets.items():
        age=round((now-m.trade[0])*1000) if m.trade else None
        live[name]=dict(age=age,lag=round((m.trade[0]-m.trade[2])*1000) if m.trade else None,
                        dropped=m.drop,ok=False,provider=m.provider,issue=m.issue,bookAge=round((now-m.book[0])*1000) if m.book else None)
        if not m.book or not 0<=now-m.book[0]<8 or age is None or not 0<=age<20000:
            continue
        _,b,a,x,y=m.book
        if a/b>1.002:
            continue
        books.append((x-y)/(x+y))
        for px,qty in m.levels:
            distance=abs(px*2/(a+b)-1)*10000
            band=sum(distance>=v for v in (.25,1,5))
            heat[3-band if qty>0 else 4+band]+=abs(qty)
        prices.append((a+b)/2)
        live[name]['ok']=True
    cb=markets['Coinbase'].trade
    price=cb[1] if cb and 0<=now-cb[0]<5 and 0<=now-cb[2]<5 else None
    fut=markets['Bybit futures']
    oi,rate=[v[1] if v and 0<=now-v[0]<120 else None for v in (fut.oi,fut.rate)]
    live['Bybit futures']['ok']=oi is not None or rate is not None
    return dict(heat=[round(x,4) for x in heat],time=now,price=price,live=live,venues=len(books),oi=oi,rate=rate,
                book=statistics.mean(books) if books else 0,
                spread=round(10000*(max(prices)/min(prices)-1),2) if prices else None)


def forecast(points,markets,t):
    valid=[s for s in points if t-WINDOW<=s['time']<t and s['venues']>=2 and s['price']]
    if (len(valid)<WINDOW*.85 or valid[0]['time']>=t-WINDOW+5 or
            valid[-1]['time']<t-1.5 or any(b['time']-a['time']>30 for a,b in zip(valid,valid[1:]))):
        return dict(signal=None,reason='Cobertura insuficiente')
    last=valid[-1]
    net=vol=large=liq=depth=0.
    for name,m in markets.items():
        if name!='Bybit futures' and not last['live'][name]['ok']:
            continue
        for s,f,v,l,q,d in m.rows:
            if t-WINDOW<=s<t:
                net+=f
                vol+=v
                large+=l
                liq+=q
                depth+=d
    if not vol:
        return dict(signal=None,reason='Sin volumen')
    recent=[p for p in valid if p['time']>=t-60]
    book=statistics.mean(p['book'] for p in recent)
    mom=math.log(last['price']/valid[0]['price'])
    speed=math.log(last['price']/recent[0]['price'])
    accel=speed-mom*60/WINDOW
    oi=last['oi']/valid[0]['oi']-1 if last['oi'] and valid[0]['oi'] else None
    # Fixed research weights; score is directional, never a calibrated probability.
    liquidity=statistics.mean((sum(p['heat'][:4])-sum(p['heat'][4:]))/
                              max(.001,sum(p['heat'])) for p in recent)
    z=(.26*net/vol+.15*book+.05*liquidity+.18*math.tanh(500*mom)+.10*math.tanh(1000*accel)
       +.08*large/vol+.05*math.tanh(depth/vol)+.05*math.tanh(liq/vol)
       +.04*math.tanh(100*(oi or 0))*math.tanh(500*mom)
       -.04*math.tanh(1000*(last['rate'] or 0)))
    return dict(signal=int(z>0) if z else None,index=round(z,6),cvd=round(net,3),
                volume=round(vol,3),large=round(large,3),liquidations=round(liq,3),
                liquidity=liquidity,book=round(book,4),oiChange=oi,rate=last['rate'],venues=last['venues'],
                dispersion=last['spread'],momentum=mom,acceleration=accel,depth=depth)


def init(db):
    db.execute('CREATE TABLE IF NOT EXISTS forecasts(period INTEGER,t INTEGER,made REAL,data TEXT,PRIMARY KEY(period,t))')
    db.execute('CREATE TABLE IF NOT EXISTS marks(t INTEGER PRIMARY KEY,price REAL)')


def record(db,points,markets,t,period):
    if not points or not t-1.5<=points[-1]['time']<t:
        return
    start=time.perf_counter()
    data=forecast(points,markets,t)
    made=time.time()
    if not t<=made<t+2:
        return
    data['ms']=round((time.perf_counter()-start)*1000,3)
    with db:
        if period==WINDOW and points[-1]['price']:
            db.execute('INSERT OR IGNORE INTO marks VALUES(?,?)',(t,points[-1]['price']))
        added=db.execute('INSERT OR IGNORE INTO forecasts VALUES(?,?,?,?)',
                   (period,t,made,json.dumps(data,allow_nan=False)))
    if added.rowcount:
        global_science.save(points,t,period,data)


def compare(rows,others):
    pairs={}
    hits=n=0
    for r in rows:
        if r['signal'] is None or r['actual'] is None:
            continue
        n+=1
        win=int(r['signal']==r['actual'])
        hits+=win
        for k,s in others.get(r['t'],{}).items():
            if s['reference']!=r['ref'] or s['actual']!=r['actual']:
                continue
            p=pairs.setdefault(k,dict(n=0,hits=0,other=0))
            p['n']+=1
            p['hits']+=win
            p['other']+=int(s['signal']==r['actual'])
    return dict(n=n,hits=hits,pairs=pairs,rows=rows[:24],total=len(rows),
                issued=sum(r['signal'] is not None for r in rows))


def reports(now):
    from . import history_panel,quality,microstructure
    result={}
    with closing(history_panel.reader(FILE)) as db:
        for period in (STEP,WINDOW):
            start=int((now-30*86400)//period)*period
            rows=[dict(t=r['t'],made=r['made'],actual=None,ref=None,final=None,**json.loads(r['data']))
                  for r in db.execute('SELECT * FROM forecasts WHERE period=? AND t>=? AND made<=? ORDER BY t DESC',(period,start,now))]
            others={}
            if rows and period==STEP:
                start=rows[-1]['t']
                end=int(now//STEP)*STEP+STEP
                with closing(history_panel.reader(ROOT/'journal.sqlite3')) as src:
                    others=history_panel.windows(src,start,end,now,True,True)
                    fixes=quality.verified(src,start,end,now)
                    base={r['t']:r for r in microstructure.raw_rows(src,start,end)}
                    for r in rows:
                        t=r['t']
                        c=base.get(t)
                        if not c:
                            continue
                        r['ref']=json.loads(c['data']).get('reference')
                        if c['checked'] and t+STEP<=c['checked']<=now:
                            r['final']=microstructure.actual(c,now,fixes)
                        if r['ref'] and r['final']:
                            r['actual']=int(r['final']>r['ref'])
                    truth={r['t']:r for r in rows}
                    for v in src.execute('SELECT * FROM microstructure_calls WHERE t>=?',(start,)):
                        t=v['t']
                        if t in truth and t<=v['made']<t+60:
                            others[t]['v8']=dict(reference=v['reference'],signal=int(v['score']>=.5),actual=truth[t]['actual'])
                for file,table in [('v9.sqlite3','decisions'),('next-cycle.sqlite3','forecast')]:
                    if not (ROOT/file).exists():
                        continue
                    with closing(history_panel.reader(ROOT/file)) as extra:
                        for v in extra.execute(f'SELECT * FROM {table} WHERE t>=? AND made<=?',(start,now)):
                            t=v['t']
                            if t not in truth or not t<=v['made']<t+STEP:
                                continue
                            d=json.loads(v['data'])
                            if table=='decisions':
                                scores={f"V9 +{v['m']}m":d['signal']} if d.get('signal') in (0,1) else {}
                            else:
                                scores={'2:49 '+k:p for k,p in d['scores'].items()}
                                scores.update({'2:49 '+k:p['score'] for k,p in d['picks'].items()})
                            for k,p in scores.items():
                                if isinstance(p,(int,float)) and 0<=p<=1:
                                    others[t][k]=dict(reference=d['ref'],signal=int(p>=.5),actual=truth[t]['actual'])
            elif period==WINDOW:
                marks=dict(db.execute('SELECT t,price FROM marks WHERE t>=? AND t<=?',(start,now)))
                for r in rows:
                    r['ref']=marks.get(r['t'])
                    r['final']=marks.get(r['t']+period)
                    if r['ref'] and r['final']:
                        r['actual']=int(r['final']>r['ref'])
            result[str(period)]=compare(rows,others)
            try:
                result[str(period)]['science']=global_science.report(rows,period,now)
            except Exception:
                import logging
                logging.exception('V9 scientific metrics unavailable')
    return result


async def publish(state):
    import logging
    last=0
    result={}
    while True:
        now=time.time()
        try:
            if now-last>=20 or state.get('refresh'):
                state['refresh']=False
                result=await asyncio.to_thread(reports,now)
                last=now
            temp=CACHE.with_suffix('.tmp')
            temp.write_text(json.dumps(dict(state,panels=result),allow_nan=False))
            temp.replace(CACHE)
        except Exception:
            logging.exception('V9 report')
        await asyncio.sleep(2)


async def run():
    ROOT.mkdir(exist_ok=True,parents=True)
    markets={k:Market() for k in feeds}
    points=deque(maxlen=WINDOW+1)
    state={}
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=None,sock_connect=10)) as session:
        tasks=[asyncio.create_task(stream(session,k,m)) for k,m in markets.items()]
        tasks.append(asyncio.create_task(publish(state)))
        with closing(sqlite3.connect(FILE)) as db:
            init(db)
            while True:
                now=time.time()
                t=int(now)
                if not points or int(points[-1]['time'])<t:
                    for period in (STEP,WINDOW):
                        if t%period==0:
                            record(db,points,markets,t,period)
                            state['refresh']=True
                    points.append(snapshot(markets,now))
                    state.update(points[-1],samples=min(WINDOW,len(points)),heatmap=[p['heat'] for p in list(points)[-600::10]])
                await asyncio.sleep(max(.001,t+.97-time.time()))
                before=time.time()
                if int(before)==t:
                    points[-1]=snapshot(markets,before)
                await asyncio.sleep(max(.001,t+1-time.time()))


if __name__=='__main__':
    asyncio.run(run())
