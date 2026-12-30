"""PRO V11. Independent prospective quarter-hour calls and read-only V10 comparison."""
import asyncio
import json
import logging
import sqlite3
import time
from collections import deque
from contextlib import closing

import aiohttp
from . import ROOT,STEP
from .global_feed import feeds,stream
from .v11_features import Sensor,take,analyze,FACTORS
from .v11_context import context,deep

FILE=ROOT/'pro-v11.sqlite3'
CACHE=ROOT/'pro-v11.json'
WEIGHT=dict(lead=.14,absorb=.10,cascade=.10,turn=.04,regime=.16,ofi=.14,depth=.10,fleeting=.02)


def init(db):
    db.execute('''CREATE TABLE IF NOT EXISTS calls(t INTEGER PRIMARY KEY CHECK(t%900=0),
                 made REAL NOT NULL CHECK(made>=t AND made<t+3), data TEXT NOT NULL)''')


def decide(d):
    if 'factors' not in d:
        return d
    parts={k:v*WEIGHT[k] for k,v in d['factors'].items() if v is not None}
    z=.20*d['baseline']+sum(parts.values())
    d.update(signal=int(z>0) if z else None,without={k:int(z-v>0) for k,v in parts.items()})
    if not z:
        d['reason']='Equilibrio exacto'
    return d


def save(db,t,made,d):
    if not t<=made<t+3:
        return False
    with db:
        return db.execute('INSERT OR IGNORE INTO calls VALUES(?,?,?)',
            (t,made,json.dumps(d,allow_nan=False))).rowcount==1


def pair(rows,older):
    wins=base=n=hits=valid=skip=0
    ab={k:dict(n=0,helped=0,hurt=0) for k in FACTORS}
    for r in rows:
        s=r.get('signal')
        y=r.get('y')
        other=older.get(r['t'])
        r['other']=None
        if other and other.get('ref') and r.get('ref')==other['ref']:
            r['other']=other.get('signal')
        if s is None:
            skip+=1
            continue
        if y is None:
            continue
        valid+=1
        hits+=int(s==y)
        for k,v in r.get('without',{}).items():
            a=ab[k]
            a['n']+=1
            a['helped']+=int(s==y and v!=y)
            a['hurt']+=int(s!=y and v==y)
        if r['other'] is None or other.get('y')!=y or r.get('final')!=other.get('final'):
            continue
        n+=1
        wins+=int(s==y)
        base+=int(r['other']==y)
    recent=[{k:v for k,v in r.items() if k in ('t','signal','reason','ref','final','y','other','made','ms')}
            for r in rows[-96:][::-1]]
    last=rows[-1] if rows else None
    return dict(n=n,v11=wins,v10=base,closed=valid,hits=hits,skipped=skip,
                ab=ab,rows=recent,last=last)


def report(now):
    from . import history_panel as hp,quality,microstructure,v10
    with closing(hp.reader(FILE)) as db:
        rows=[dict(t=t,made=m,**json.loads(data)) for t,m,data in db.execute(
            'SELECT t,made,data FROM calls WHERE made<=? AND t>=? ORDER BY t',(now,now-30*86400))]
    if not rows:
        return pair([],{}),[]
    first=rows[0]['t']
    with closing(hp.reader(ROOT/'journal.sqlite3')) as db:
        fixes=quality.verified(db,first,int(now)+1,now)
        lookup={c['t']:c for c in db.execute('''SELECT c.t,c.data,c.made,c.final,c.checked,v.final vf,v.checked vc
            FROM calls c LEFT JOIN v6_calls v ON c.t=v.t WHERE c.t>=?''',(first,))}
        for r in rows:
            r.update(y=None,final=None,ref=None)
            c=lookup.get(r['t'])
            if not c or not r['t']<=c['made']<=min(now,r['t']+60):
                continue
            ref=json.loads(c['data']).get('reference')
            if not ref or ref<=0:
                continue
            r['ref']=ref
            final=microstructure.actual(c,now,fixes)
            if final and now>=r['t']+STEP:
                r.update(y=int(final>ref),final=final)
    older={}
    if v10.FILE.exists():
        with closing(hp.reader(v10.FILE)) as db:
            older={r['t']:r for r in v10.history(db,now) if r['t']>=first}
    return pair(rows,older),[r['turnObserved'] for r in rows if r.get('turnObserved') is not None][-480:]


def live_context(cache,now):
    return {k:v for k,v in cache.items() if 0<=now-v['seen']<v['ttl']}


async def publish(state,cache,market):
    last=0
    result=pair([],{})
    while True:
        try:
            now=time.time()
            if state.pop('changed',False) or now-last> (3 if now%STEP<50 else 20):
                result,state['prior']=await asyncio.to_thread(report,now)
                last=now
            point=take(market,time.time())
            payload=dict(updated=time.time(),**result,live=point,samples=state['samples'],
                         external=live_context(cache,time.time()))
            tmp=CACHE.with_suffix('.tmp')
            tmp.write_text(json.dumps(payload,allow_nan=False))
            tmp.replace(CACHE)
        except Exception:
            logging.exception('V11 report')
        await asyncio.sleep(.5 if time.time()%STEP<5 else 2)


async def run():
    ROOT.mkdir(exist_ok=True,parents=True)
    market={k:Sensor() for k in feeds}
    state=dict(prior=[],samples=0)
    cache={}
    points=deque(maxlen=1810)
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=None,sock_connect=10)) as session:
        with closing(sqlite3.connect(FILE,timeout=.25)) as db:
            init(db)
            tasks=[asyncio.create_task(stream(session,k,m)) for k,m in market.items()]
            tasks.extend([asyncio.create_task(context(session,cache)),
                          asyncio.create_task(deep(session,market['Bybit'])),
                          asyncio.create_task(publish(state,cache,market))])
            slot=int(time.time()//STEP)*STEP
            while True:
                now=time.time()
                t=int(now//STEP)*STEP
                if t>slot:
                    slot=t
                    start=time.perf_counter()
                    try:
                        d=decide(analyze(points,market,t,state['prior']))
                        d.update(ms=round((time.perf_counter()-start)*1000,3),
                                 external=live_context(cache,t))
                        if save(db,t,time.time(),d):
                            state['changed']=True
                    except Exception:
                        logging.exception('V11 opening failed')
                        save(db,t,time.time(),dict(signal=None,reason='Error de cálculo'))
                now=time.time()
                points.append(take(market,now))
                state['samples']=min(1800,len(points))
                await asyncio.sleep(max(.001,(int(now*2)+1)/2-time.time()))


if __name__=='__main__':
    asyncio.run(run())
