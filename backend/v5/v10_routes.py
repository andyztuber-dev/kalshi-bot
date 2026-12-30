"""Supervise the V10 reader separately from the Coinbase and Global workers."""
import asyncio
import json
import logging
import os
import signal
import sys
import time

from fastapi import APIRouter, Response
from . import ROOT

router=APIRouter(prefix='/api/pro-v10')
task=None


async def supervise():
    env={k:v for k,v in os.environ.items() if k in {
        'PATH','HOME','PYTHONPATH','VIRTUAL_ENV','V5_HOME','LD_LIBRARY_PATH'}}
    env.update(OMP_NUM_THREADS='1',OPENBLAS_NUM_THREADS='1',MKL_NUM_THREADS='1')
    while True:
        child=None
        try:
            child=await asyncio.create_subprocess_exec(sys.executable,'-m','backend.v5.v10',
                                                       env=env,start_new_session=True)
            code=await child.wait()
            logging.warning('V10 exited %s',code)
        except Exception:
            logging.exception('Cannot start V10')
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
async def start_v10():
    global task
    if task is None or task.done():
        task=asyncio.create_task(supervise())


@router.on_event('shutdown')
async def stop_v10():
    if task:
        task.cancel()
        await asyncio.gather(task,return_exceptions=True)


@router.get('/status')
def status(response:Response):
    response.headers['Cache-Control']='no-store'
    now=time.time()
    data=dict(offline=True)
    feeds={}
    try:
        saved=json.loads((ROOT/'pro-v10.json').read_text())
        if 0<=now-saved['updated']<10:
            data=saved
    except (OSError,ValueError,KeyError):
        pass
    try:
        current=json.loads((ROOT/'global-btc-v1.json').read_text())
        if 0<=now-current['time']<10:
            feeds={k:current[k] for k in ('price','venues','live','samples','time')}
    except (OSError,ValueError,KeyError):
        pass
    return dict(server=now,feeds=feeds,**data)
