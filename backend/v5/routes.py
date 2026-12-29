"""A read-only status endpoint and an isolated, supervised collector process."""
import asyncio
import json
import logging
import os
import sys
import time

from fastapi import APIRouter, Response
from . import ROOT, display_cache

router = APIRouter(prefix="/api/v5",tags=["Coinbase research"])
_task = None


async def supervise():
    # No credentials for trading platforms are passed on to the worker.
    env = {k:v for k,v in os.environ.items() if k in {
        "PATH","PYTHONPATH","HOME","LANG","LD_LIBRARY_PATH","VIRTUAL_ENV","V5_HOME",
        "DATABASE_URL","SSL_CERT_FILE","SSL_CERT_DIR","HTTPS_PROXY","HTTP_PROXY","NO_PROXY"}}
    env.update(OMP_NUM_THREADS="1",OPENBLAS_NUM_THREADS="1",MKL_NUM_THREADS="1",NUMEXPR_NUM_THREADS="1")
    while True:
        process = None
        try:
            process = await asyncio.create_subprocess_exec(sys.executable,"-m","backend.v5.worker",env=env)
            code = await process.wait()
            logging.warning("Coinbase research worker exited with code %s",code)
        except Exception:
            logging.exception("Cannot run Coinbase research worker")
        finally:
            if process and process.returncode is None:
                process.terminate()
                try:
                    await asyncio.wait_for(process.wait(),5)
                except asyncio.TimeoutError:
                    process.kill()
                    await process.wait()
        await asyncio.sleep(30)


@router.on_event("startup")
async def start():
    global _task
    if _task is None or _task.done():
        _task = asyncio.create_task(supervise())


@router.on_event("shutdown")
async def stop():
    if _task is not None:
        _task.cancel()
        await asyncio.gather(_task,return_exceptions=True)


@router.get("/status")
def status(response: Response):
    response.headers["Cache-Control"] = "no-store"
    now = time.time()
    try:
        current = display_cache.read(ROOT)
    except (OSError,ValueError):
        return {"status":"starting","server_at":now,"simulation":True}
    fresh = 0<=now-current["updated"]<=20
    current.update(status="ok" if fresh else "stale",server_at=now)
    for section in (current,current.get("recovery",{}),current.get("blend",{}),current.get("trials",{}),current.get("adaptive",{}),current.get("v6",{}),current.get("hour_selector",{}),current.get("weighted_hour",{}),current.get("historical_hour",{}),current.get("v7",{})):
        live = section.get("live")
        if live and (not fresh or not live["start"]<=now<live["end"]):
            section["live"] = None
    return current


@router.get("/history-panel")
def history_panel_report(response: Response, day: str = None, compare: str = None):
    from sqlite3 import Error
    from fastapi import HTTPException
    from . import history_panel
    response.headers["Cache-Control"] = "no-store"
    try:
        return history_panel.report(ROOT,time.time(),day,compare)
    except ValueError:
        raise HTTPException(status_code=400,detail="Fecha no disponible")
    except Error:
        raise HTTPException(status_code=503,detail="Preparando archivo diario")


@router.get("/motors")
def motor_report(response: Response, start: int, end: int):
    from sqlite3 import Error
    from fastapi import HTTPException
    from .history_panel import motor_range
    response.headers["Cache-Control"]="no-store"
    try:
        return motor_range(ROOT,time.time(),start,end)
    except (ValueError,OverflowError):
        raise HTTPException(status_code=400,detail="Elige hasta 32 días en intervalos de 15 minutos")
    except Error:
        raise HTTPException(status_code=503,detail="Registro no disponible")


@router.get("/delay/{minutes}/{report}")
def delayed_report(minutes:int,report:str,response:Response,start:int=None,end:int=None,day:str=None,compare:str=None):
    from contextlib import closing
    from fastapi import HTTPException
    from sqlite3 import Error
    from . import delayed,history_panel
    response.headers["Cache-Control"]="no-store"
    if minutes not in (3,5) or report not in ("status","history-panel","motors"):
        raise HTTPException(404)
    now=time.time()
    try:
        with closing(history_panel.reader(ROOT/"journal.sqlite3")) as db:
            if report=="status":
                snapshot=display_cache.read(ROOT)
                result=delayed.status(db,minutes,now,snapshot["updated"])
                for key in ("book_count","book_target","depth","balanced_fit","balanced_error"):
                    if key in snapshot:
                        result[key]=snapshot[key]
                return result
            if report=="history-panel":
                return delayed.daily(db,minutes,now,day,compare)
            if start is None or end is None or start<0 or end>now+366*86400 or start%900 or end%900 or not 0<end-start<=32*86400:
                raise ValueError()
            return delayed.archive(db,minutes,now,start,end)
    except ValueError:
        raise HTTPException(400,detail="Fecha no disponible")
    except (OSError,Error):
        raise HTTPException(503,detail="Preparando el panel")


@router.get("/microstructure")
def microstructure_report(response: Response):
    """Read-only independent challenger; never feed it into existing selectors."""
    from contextlib import closing
    from sqlite3 import Error
    from . import history_panel, microstructure
    response.headers["Cache-Control"]="no-store"
    now=time.time()
    try:
        with closing(history_panel.reader(ROOT/"journal.sqlite3")) as db:
            if not db.execute("SELECT 1 FROM sqlite_master WHERE name='microstructure_calls'").fetchone():
                return {"status":"starting","simulation":True,"server_at":now}
            return microstructure.report(db,now)
    except (OSError,Error):
        return {"status":"unavailable","simulation":True,"server_at":now}


@router.get("/storage")
def storage(response:Response):
    response.headers["Cache-Control"]="no-store"
    try:
        return display_cache.usage(ROOT)
    except OSError:
        return {"alert":None}
