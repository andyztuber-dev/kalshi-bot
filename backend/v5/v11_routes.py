"""Supervise the V11 reader separately from the Coinbase and Global workers."""
import asyncio
import json
import logging
import os
import signal
import sys
import time

from fastapi import APIRouter, Response
from . import ROOT

router=APIRouter(prefix='/api/pro-v11')
task=None


async def supervise():
    env={k:v for k,v in os.environ.items() if k in {
        'PATH','HOME','PYTHONPATH','VIRTUAL_ENV','V5_HOME','LD_LIBRARY_PATH'}}
    env.update(OMP_NUM_THREADS='1',OPENBLAS_NUM_THREADS='1',MKL_NUM_THREADS='1')
    while True:
        child=None
        try:
            child=await asyncio.create_subprocess_exec(sys.executable,'-m','backend.v5.v11',
                                                       env=env,start_new_session=True)
            code=await child.wait()
            logging.warning('V11 exited %s',code)
        except Exception:
            logging.exception('Cannot start V11')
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
async def start_v11():
    global task
    if task is None or task.done():
        task=asyncio.create_task(supervise())


@router.on_event('shutdown')
async def stop_v11():
    if task:
        task.cancel()
        await asyncio.gather(task,return_exceptions=True)


@router.get('/status')
def status(response:Response):
    response.headers['Cache-Control']='no-store'
    now=time.time()
    data=dict(offline=True)
    try:
        data=json.loads((ROOT/'pro-v11.json').read_text())
        if not 0<=now-data['updated']<12:
            data=dict(offline=True)
    except (OSError,ValueError,KeyError):
        data=dict(offline=True)
    return dict(server=now,**data)
