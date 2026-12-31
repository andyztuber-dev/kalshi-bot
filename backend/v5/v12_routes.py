"""Supervise the V12 reader separately from the Coinbase and Global workers."""
import asyncio
import json
import logging
import os
import signal
import sys
import time

from fastapi import APIRouter, Response
from . import ROOT

router=APIRouter(prefix='/api/pro-v12')
task=None


async def supervise():
    env={k:v for k,v in os.environ.items() if k in {
        'PATH','HOME','PYTHONPATH','VIRTUAL_ENV','V5_HOME','LD_LIBRARY_PATH'}}
    env.update(OMP_NUM_THREADS='1',OPENBLAS_NUM_THREADS='1',MKL_NUM_THREADS='1')
    while True:
        child=None
        try:
            child=await asyncio.create_subprocess_exec(sys.executable,'-m','backend.v5.v12',
                                                       env=env,start_new_session=True)
            code=await child.wait()
            logging.warning('V12 exited %s',code)
        except Exception:
            logging.exception('Cannot start V12')
        finally:
            if child and child.returncode is None:
                try:
                    os.killpg(child.pid,signal.SIGTERM)
                    await asyncio.wait_for(child.wait(),3)
                except asyncio.TimeoutError:
                    os.killpg(child.pid,signal.SIGKILL)
                    await child.wait()
                except ProcessLookupError:
                    pass
        await asyncio.sleep(8)


@router.on_event('startup')
async def start_v12():
    global task
    if task is None or task.done():
        task=asyncio.create_task(supervise())


@router.on_event('shutdown')
async def stop_v12():
    if task:
        task.cancel()
        await asyncio.gather(task,return_exceptions=True)


@router.get('/status')
def status(response:Response):
    response.headers['Cache-Control']='no-store'
    now=time.time()
    data=dict(offline=True)
    try:
        data=json.loads((ROOT/'pro-v12.json').read_text())
        if not 0<=now-data['updated']<12:
            data=dict(offline=True)
    except (OSError,ValueError,KeyError):
        data=dict(offline=True)
    return dict(server=now,**data)


@router.get('/history')
def history(response:Response,offset:int=0):
    from contextlib import closing
    from .history_panel import reader
    import sqlite3
    response.headers['Cache-Control']='no-store'
    if not (ROOT/'v12.sqlite3').exists():
        return []
    with closing(reader(ROOT/'v12.sqlite3')) as db:
        rows=[dict(t=t,d=d,made=made,final=final,**json.loads(data))
              for t,d,made,data,final in db.execute("""SELECT t,delay,made,data,final
              FROM marks LEFT JOIN outcomes USING(t) ORDER BY t DESC,delay DESC LIMIT 80 OFFSET ?""",
              (max(0,offset),))]
    for path,sql in [('v9.sqlite3','SELECT t,m*60,data FROM decisions WHERE t BETWEEN ? AND ?'),
                     ('next-cycle.sqlite3','SELECT t,169,data FROM forecast WHERE t BETWEEN ? AND ?')]:
        if not rows or not (ROOT/path).exists():
            continue
        try:
            with closing(reader(ROOT/path)) as db:
                other={(t,d):json.loads(raw) for t,d,raw in db.execute(sql,(rows[-1]['t'],rows[0]['t']))}
            for row in rows:
                item=other.get((row['t'],row['d']))
                if item and item.get('ref')==row.get('ref'):
                    row['v9']=item.get('signal') if row['d']!=169 else item['picks'].get('v9',{}).get('score')
        except (sqlite3.Error,ValueError,KeyError):
            logging.exception('V12 comparison')
    for key in ('v10','v11'):
        path=ROOT/f'pro-{key}.sqlite3'
        if not rows or not path.exists():
            continue
        try:
            with closing(reader(path)) as db:
                other={t:json.loads(raw) for t,raw in db.execute(
                    'SELECT t,data FROM calls WHERE t BETWEEN ? AND ?', (rows[-1]['t'],rows[0]['t']))}
            refs={}
            if key=='v11':
                with closing(reader(ROOT/'journal.sqlite3')) as db:
                    refs=dict(db.execute("""SELECT t,json_extract(data,'$.reference') FROM calls
                        WHERE t BETWEEN ? AND ? AND made BETWEEN t AND t+60""",(rows[-1]['t'],rows[0]['t'])))
            for row in rows:
                item=other.get(row['t'])
                if item and row.get('ref') and (refs.get(row['t']) if key=='v11' else item.get('ref'))==row['ref']:
                    row[key]=item.get('signal')
        except (sqlite3.Error,ValueError,KeyError):
            logging.exception('V12 opening comparison')
    return rows

# Export the independent panel routes together without changing either prefix.
from .v13_routes import router as v13_router
v12_router = router
router = APIRouter()
router.include_router(v12_router)
router.include_router(v13_router)
