"""Supervise the V13 reader separately from the Coinbase and Global workers."""
import asyncio
import json
import logging
import os
import signal
import sys
import time

from fastapi import APIRouter, Response
from . import ROOT

router=APIRouter(prefix='/api/pro-v13')
task=None
research_task=None


async def supervise():
    env={k:v for k,v in os.environ.items() if k in {
        'PATH','HOME','PYTHONPATH','VIRTUAL_ENV','V5_HOME','LD_LIBRARY_PATH'}}
    env.update(OMP_NUM_THREADS='1',OPENBLAS_NUM_THREADS='1',MKL_NUM_THREADS='1')
    while True:
        child=None
        try:
            child=await asyncio.create_subprocess_exec(sys.executable,'-m','backend.v5.v13',
                                                       env=env,start_new_session=True)
            code=await child.wait()
            logging.warning('V13 exited %s',code)
        except Exception:
            logging.exception('Cannot start V13')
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
async def start_v13():
    global task
    global research_task
    from .v13_research import research
    if research_task is None or research_task.done():
        research_task=asyncio.create_task(research())
    if task is None or task.done():
        task=asyncio.create_task(supervise())


@router.on_event('shutdown')
async def stop_v13():
    if research_task:
        research_task.cancel()
        await asyncio.gather(research_task,return_exceptions=True)
    if task:
        task.cancel()
        await asyncio.gather(task,return_exceptions=True)


@router.get('/status')
def status(response:Response):
    response.headers['Cache-Control']='no-store'
    now=time.time()
    data=dict(offline=True)
    try:
        data=json.loads((ROOT/'pro-v13.json').read_text())
        if not 0<=now-data['updated']<12:
            data=dict(offline=True)
    except (OSError,ValueError,KeyError):
        data=dict(offline=True)
    from . import lab, v13_reference
    data['external']={k:lab.external.get(k) for k in ('range','terry')}
    try:
        v13_reference.attach(data.get('history'))
        data['trial']=v13_reference.evaluate(data.get('history',[]))
    except Exception:
        logging.exception('V13 comparison unavailable')
    try:
        chart=json.loads((ROOT/'pro-v12.json').read_text())
        if chart['t']==int(now//900)*900 and 0<=now-chart['updated']<6:
            data['marketView']={k:chart[k] for k in ('chart','market','ref','t','updated')}
    except (OSError,ValueError,KeyError,TypeError):
        pass
    from . import v13_research
    data.update(research=v13_research.model,block=v13_research.chain)
    data.update(dynamic=v13_research.blue,lastRange=v13_research.purple)
    try:
        data['coverage']=v13_research.coverage(data.get('history',[]))
    except Exception:
        logging.exception('Range comparison unavailable')
    return dict(server=now,**data)



@router.get('/bands')
async def band_stream():
    """Publish the shared one-second calculation without per-viewer simulations."""
    from fastapi.responses import StreamingResponse
    from . import v13_research

    async def frames():
        previous=None
        while True:
            payload=json.dumps([v13_research.blue,v13_research.purple],allow_nan=False)
            if payload!=previous:
                yield 'data: '+payload+'\n\n'
                previous=payload
            await asyncio.sleep(.1 if v13_research.blue else .5)
    return StreamingResponse(frames(),media_type='text/event-stream',
        headers={'Cache-Control':'no-cache, no-transform','X-Accel-Buffering':'no'})
