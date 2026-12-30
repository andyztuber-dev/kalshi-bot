import asyncio
import json
import logging
import os
import sys
import time

from fastapi import APIRouter,Response
from . import ROOT

router=APIRouter(prefix='/api/global-btc')
task=None


async def supervise():
    env={k:v for k,v in os.environ.items() if k in {
        'PATH','HOME','PYTHONPATH','VIRTUAL_ENV','V5_HOME','SSL_CERT_FILE','SSL_CERT_DIR','LD_LIBRARY_PATH'}}
    while True:
        child=None
        try:
            child=await asyncio.create_subprocess_exec(sys.executable,'-m','backend.v5.global_btc',env=env)
            await child.wait()
        except Exception:
            logging.exception('Global BTC unavailable')
        finally:
            if child and child.returncode is None:
                child.terminate()
                await child.wait()
        await asyncio.sleep(15)


@router.on_event('startup')
async def start_global():
    global task
    if task is None or task.done():
        task=asyncio.create_task(supervise())


@router.on_event('shutdown')
async def stop_global():
    if task:
        task.cancel()
        await asyncio.gather(task,return_exceptions=True)


@router.get('/status')
def status(response:Response):
    response.headers['Cache-Control']='no-store'
    now=time.time()
    try:
        data=json.loads((ROOT/'global-btc-v1.json').read_text())
        if 0<=now-data['time']<12:
            return dict(server=now,**data)
    except (OSError,ValueError,KeyError):
        pass
    return dict(server=now,offline=True)
