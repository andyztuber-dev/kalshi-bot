"""Read-only Pro presentation for the two independent BTC experiments."""
import json
import time
from contextlib import closing
from datetime import date
from functools import lru_cache

from fastapi import APIRouter, HTTPException, Response
from . import ROOT, STEP, delayed, history_panel as hp, next_cycle

router = APIRouter(prefix='/pro-view')
MODES = {'a': 5, 'b': 10, 'c': 13, 'next': 169 / 60}


def read(root, mode, now):
    if mode == 'next':
        return next_cycle.records(root, now)
    with closing(hp.reader(root/'v9.sqlite3')) as db:
        calls = list(db.execute('SELECT * FROM decisions WHERE m=? AND made<=? ORDER BY t DESC',
                                (MODES[mode], now)))
    if not calls:
        return []
    with closing(hp.reader(root/'journal.sqlite3')) as db:
        bases = {r['t']: r for r in delayed.records(db, 5, now, calls[-1]['t'])}
    out = []
    for call in calls:
        r = bases.get(call['t'])
        data = json.loads(call['data'])
        if not r or r['ref'] != data['ref'] or r['made'] > call['made']:
            continue
        r.update(made=call['made'],price=data['price'],reason=data['reason'])
        if data['signal'] in (0,1):
            r['picks']['v9'] = dict(model='v9',score=data['signal'])
        out.append(r)
    return out


def slot(r):
    return dict(t=r['t'], signals=delayed.signals(r))


def summary(rows,now):
    t=int(now//STEP)*STEP
    live=next((r for r in rows if r['t']==t),None)
    history=[]
    comparison={}
    stats_rows=[]
    for r in rows:
        scores={**r['scores'],**{k:v['score'] for k,v in r['picks'].items()}}
        stats_rows.append(dict(t=r['t'],scores=scores,y=r['y']))
        if r['y'] is not None:
            if len(history)<20:
                history.append(slot(r))
            if 'weighted' in scores:
                main=int(scores['weighted']>=.5)==r['y']
                for k in ('original','weighted','historical','v7','v7_test','v8','v9'):
                    if k in scores:
                        c=comparison.setdefault(k,dict(n=0,hits=0,base=0))
                        c['n']+=1
                        c['hits']+=int((scores[k]>=.5)==r['y'])
                        c['base']+=int(main)
    def common(keys,trial=False):
        start=rows[-1]['t'] if rows else now
        sample=[r for r in stats_rows if r['y'] is not None and all(k in r['scores'] for k in keys)
                and (not trial or r['t']<start+30*86400)]
        return dict(n=len(sample),**{k:sum((r['scores'][k]>=.5)==r['y'] for r in sample) for k in keys})
    three=('original','weighted','historical')
    four=three+('v7',)
    groups=dict(old=common(three),all=common(four),trial=common(four,True))
    active=None
    if live:
        active=dict(t=t,made=live['made'],ref=live['ref'],price=live['price'],
                    scores=live['scores'],reason=live.get('reason'),
                    picks={k:dict(model=v['model'],score=v['score']) for k,v in live['picks'].items()})
    return dict(updated=now,groups=groups,live=active,history=history,comparison=comparison,
                hourly=dict(timezone='America/Chicago',models=delayed.models(stats_rows)))


def daily(rows, now, day, compare):
    today=hp.local(now).date().isoformat()
    days=sorted({today}|{hp.local(r['t']).date().isoformat() for r in rows}, reverse=True)
    day=day or today
    if day not in days or (compare and compare not in days):
        raise HTTPException(400,'Fecha no disponible')
    def leaders(key):
        if not key:
            return None
        d=date.fromisoformat(key)
        a,b=hp.midnight(d),hp.midnight(d+hp.DAY)
        # No snapshot was written by these experiments. Reconstruct only from prior windows.
        prior=delayed.models([r for r in rows if r['t']+STEP<a])
        best={}
        for h in range(24):
            hour=f'{h:02}'
            ranked=hp.historical_hour.ranking(prior,hour)
            if not ranked:
                continue
            k,hits,n=ranked[0]
            times=[t for t in range(a,b,STEP) if hp.local(t).strftime('%H')==hour]
            closed=[r for r in rows if r['t'] in times and r['y'] is not None and k in r['scores']]
            best[hour]=dict(model=k,hits=hits,n=n,expected=len(times),closed=len(closed),
                            correct=sum((r['scores'][k]>=.5)==r['y'] for r in closed))
        return dict(day=key,leaders=best,reconstructed=True)
    h=int(now//3600)*3600
    index={r['t']:slot(r) for r in rows if h-3600<=r['t']<h+3600}
    return dict(days=days,now=now,selected=leaders(day),
                comparison=leaders(compare or next((k for k in days if k<day),None)),
                slots=[index.get(t,dict(t=t,signals={})) for t in range(h-3600,h+3600,STEP)])


@lru_cache(maxsize=8)
def cached(mode,second):
    return summary(read(ROOT,mode,second),second)


def check(mode,response):
    if mode not in MODES:
        raise HTTPException(404)
    response.headers['Cache-Control']='no-store'
    return time.time()


@router.get('/{mode}/status')
def status(mode:str,response:Response):
    now=check(mode,response)
    return dict(server=now,**cached(mode,int(now)))


@router.get('/{mode}/motors')
def motors(mode:str,start:int,end:int,response:Response):
    now=check(mode,response)
    if not 0<end-start<=33*86400 or start%STEP or end%STEP:
        raise HTTPException(400)
    rows=read(ROOT,mode,now)
    index={r['t']:slot(r) for r in rows if start<=r['t']<end}
    return dict(mode=mode,delay=MODES[mode],start=start,end=end,now=now,
                first=rows[-1]['t'] if rows else int(now//STEP)*STEP,
                slots=[index.get(t,dict(t=t,signals={})) for t in range(start,end,STEP)])


@router.get('/{mode}/history-panel')
def history(mode:str,response:Response,day:str=None,compare:str=None):
    now=check(mode,response)
    return daily(read(ROOT,mode,now),now,day,compare)
