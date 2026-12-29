"""Independent XAU/USD spot monitor. Read-only public quotes and a private journal."""
import asyncio
import csv
import json
import logging
import math
import os
import sqlite3
import time
import urllib.request
from contextlib import closing
from datetime import datetime,timedelta,timezone
from pathlib import Path
from zoneinfo import ZoneInfo,ZoneInfoNotFoundError

from fastapi import APIRouter, Response
from .gold_signal import STEP,features,score,bucket

router=APIRouter(prefix="/api/gold",tags=["Gold research"])
ROOT=Path(os.getenv("GOLD_HOME") or ("/data/gold15" if os.getenv("RAILWAY_ENVIRONMENT") else ".gold15"))
QUOTE="https://forex-data-feed.swissquote.com/public-quotes/bboquotes/instrument/XAU/USD"
CHART="https://chart-data.bullionvault.com/prices/CSV/AUX/USD/3600/Full"
MODEL=json.loads(Path(__file__).with_name("gold_model.json").read_text())
LOG=logging.getLogger(__name__)
try:
    NY=ZoneInfo("America/New_York")
except ZoneInfoNotFoundError:
    NY=timezone(timedelta(hours=-5))


def get(url):
    req=urllib.request.Request(url,headers={"Cache-Control":"no-cache","Accept":"*/*"})
    with urllib.request.urlopen(req,timeout=8) as r:
        return r.read()


def quote(raw,now):
    for item in json.loads(raw):
        if item["topo"]["platform"]!="SwissquoteLtd":
            continue
        for pair in item["spreadProfilePrices"]:
            if pair["spreadProfile"]!="prime":
                continue
            bid,ask=float(pair["bid"]),float(pair["ask"])
            ts=float(item["ts"])/1000
            if not (math.isfinite(ask) and 0<bid<=ask<bid*1.02 and 0<ts<=now+2):
                raise ValueError("invalid quote")
            return dict(price=round((bid+ask)/2,5),bid=bid,ask=ask,ts=ts)
    raise ValueError("missing XAU/USD quote")


def chart(raw,now):
    # Separate display only. These hourly points are never inputs or outcomes.
    points={}
    for row in list(csv.reader(raw.decode().splitlines()))[1:]:
        try:
            t=datetime.strptime(row[0],"%H:%M:%S %d-%b-%Y").replace(tzinfo=timezone.utc).timestamp()
            price=float(row[7])
            if now-8*86400<=t<=now and math.isfinite(price) and price>0:
                points[t]=price
        except (ValueError,IndexError):
            continue
    return sorted(points.items())


def weekend(now):
    d=datetime.fromtimestamp(now,NY)
    return d.weekday()==5 or (d.weekday()==4 and d.hour>=17) or (d.weekday()==6 and d.hour<18)


def connect(path):
    db=sqlite3.connect(path,timeout=4)
    db.row_factory=sqlite3.Row
    db.executescript("""
      CREATE TABLE IF NOT EXISTS refs(
        t INTEGER PRIMARY KEY CHECK(t%900=0), price REAL NOT NULL CHECK(price>0),
        stamp REAL NOT NULL CHECK(stamp>=t AND stamp<t+60),
        received REAL NOT NULL CHECK(received>=stamp AND received<t+60));
      CREATE TABLE IF NOT EXISTS signals(
        t INTEGER PRIMARY KEY REFERENCES refs(t), made REAL NOT NULL CHECK(made>=t AND made<t+60),
        hybrid REAL NOT NULL CHECK(hybrid BETWEEN 0 AND 1),
        empirical REAL NOT NULL CHECK(empirical BETWEEN 0 AND 1), bin TEXT NOT NULL);
      CREATE TABLE IF NOT EXISTS bars(t INTEGER PRIMARY KEY,o REAL,h REAL,l REAL,c REAL,stamp REAL);
      CREATE TABLE IF NOT EXISTS gold_spreads(t INTEGER PRIMARY KEY,bps REAL NOT NULL);
      CREATE TABLE IF NOT EXISTS ticks(t INTEGER PRIMARY KEY,price REAL);
    """)
    return db


def record(db,q,now,clock=time.time):
    t=int(now//STEP)*STEP
    ts=q["ts"]
    if weekend(now) or not 0<=now-ts<=15:
        return
    with db:
        db.execute("INSERT OR IGNORE INTO ticks VALUES(?,?)",(int(ts//60)*60,q["price"]))
        db.execute("DELETE FROM ticks WHERE t<?",(now-2*86400,))
        db.execute("""INSERT INTO bars VALUES(?,?,?,?,?,?) ON CONFLICT(t) DO UPDATE SET
            h=max(h,excluded.h),l=min(l,excluded.l),c=excluded.c,stamp=excluded.stamp
            WHERE excluded.stamp>=stamp""",(int(ts//60)*60,*([q["price"]]*4),ts))
        db.execute("DELETE FROM bars WHERE t<?",(now-2*86400,))
        if q.get('ask') and q.get('bid'):
            db.execute("INSERT OR REPLACE INTO gold_spreads VALUES(?,?)",
                       (int(ts//60)*60,10000*(q['ask']-q['bid'])/q['price']))
            db.execute("DELETE FROM gold_spreads WHERE t<?",(now-2*86400,))
        if not t<=ts<=now<t+60:
            return
        ins=db.execute("INSERT OR IGNORE INTO refs VALUES(?,?,?,?)",(t,q["price"],ts,now))
        if ins.rowcount!=1:
            return
        refs=dict(db.execute("SELECT t,price FROM refs WHERE t>=? AND t<?",(t-16*STEP,t)))
        x=features(t,q["price"],refs)
        if not x:
            return
        key=bucket(x)
        extra=db.execute("""SELECT coalesce(sum(b.price>a.price),0),count(*) FROM signals s
            JOIN refs a ON a.t=s.t JOIN refs b ON b.t=s.t+900
            WHERE s.bin=? AND b.t<=? AND s.t>=?""",(key,t,t-60*86400)).fetchone()
        p,e=score(MODEL,x,extra)
        made=clock()
        if now<=made<t+60:
            db.execute("INSERT INTO signals VALUES(?,?,?,?,?)",(t,made,p,e,key))


def snapshot(db,now):
    t=int(now//STEP)*STEP
    rows=db.execute("""SELECT s.*,a.price AS ref,b.price AS final FROM signals s
         JOIN refs a ON a.t=s.t LEFT JOIN refs b ON b.t=s.t+900
         ORDER BY s.t DESC""").fetchall()
    stats=dict(n=0,hybrid=0,empirical=0,pending=0,missing=0)
    for r in rows:
        if r["final"] is None:
            stats["pending" if now<r["t"]+STEP+60 else "missing"]+=1
            continue
        stats["n"]+=1
        for k in ("hybrid","empirical"):
            stats[k]+=int((r[k]>=.5)==(r["final"]>r["ref"]))
    live=dict(rows[0]) if rows and rows[0]["t"]==t and rows[0]["made"]<=now else None
    anchor=db.execute("SELECT t,price FROM refs WHERE t=?",(t,)).fetchone()
    ticks=[tuple(r) for r in db.execute("SELECT t,price FROM ticks WHERE t>=? ORDER BY t",(now-21600,))]
    return dict(live=live,anchor=dict(anchor) if anchor else None,history=[dict(r) for r in rows[:20]],
                stats=stats,ticks=ticks,updated=now,
                bars=[tuple(r) for r in db.execute("SELECT t,o,h,l,c FROM bars ORDER BY t DESC LIMIT 1440")][::-1])


_state={}
_week=[]
_tasks=[]


def update():
    ROOT.mkdir(parents=True,exist_ok=True)
    with closing(connect(ROOT/"spot.sqlite3")) as db:
        try:
            raw=get(QUOTE)
            now=time.time()
            q=quote(raw,now)
        except Exception:
            return dict(snapshot(db,time.time()),error=True,quote=_state.get("quote"))
        record(db,q,now)
        return dict(snapshot(db,time.time()),quote=q)


async def monitor():
    global _state
    while True:
        try:
            _state=await asyncio.to_thread(update)
        except Exception:
            LOG.exception("Gold quote monitor retry")
            _state={**_state,"error":True}
        now=time.time()
        delay=60 if weekend(now) else (3 if now%STEP<60 else 10)
        await asyncio.sleep(min(delay,STEP-now%STEP+.2))


async def hourly():
    global _week
    while True:
        try:
            data=await asyncio.to_thread(get,CHART)
            _week=chart(data,time.time())
        except Exception:
            LOG.warning("Gold hourly chart unavailable")
        await asyncio.sleep(1800 if _week else 90)


@router.on_event("startup")
async def start_gold():
    _tasks.extend([asyncio.create_task(monitor()),asyncio.create_task(hourly()),asyncio.create_task(monitor_pro())])


@router.on_event("shutdown")
async def stop_gold():
    for task in _tasks:
        task.cancel()
    await asyncio.gather(*_tasks,return_exceptions=True)
    _tasks.clear()


@router.get("/status")
def status(response:Response):
    response.headers["Cache-Control"]="no-store"
    now=time.time()
    out=dict(_state,server_at=now,simulation=True,source="Swissquote XAU/USD",week=_week,
             model={k:MODEL[k] for k in ("check","last_bar","n")})
    q=out.get("quote")
    if not _state:
        state="starting"
    elif out.get("error"):
        state="offline"
    elif weekend(now):
        state="weekend"
    elif not q or not 0<=now-q["ts"]<=30:
        state="stale"
    else:
        state="ok"
    if state!="ok" or (out.get("live") and not out["live"]["t"]<=now<out["live"]["t"]+STEP):
        out["live"]=None
    out["status"]=state
    return out


_pro={}

def read_pro():
    from .gold_pro import refresh
    ROOT.mkdir(parents=True,exist_ok=True)
    with closing(connect(ROOT/"spot.sqlite3")) as db:
        return refresh(db)

async def monitor_pro():
    global _pro
    previous=None
    while True:
        try:
            now=time.time()
            signature=(int(now//900),(_state.get('live') or {}).get('t'),
                       (_state.get('anchor') or {}).get('t'),now%900>=60)
            if signature!=previous:
                _pro=await asyncio.to_thread(read_pro)
                previous=signature
        except Exception:
            LOG.exception('Independent gold panel refresh failed')
            await asyncio.sleep(10)
        await asyncio.sleep(2)

@router.get('/pro')
def pro_status(response:Response):
    response.headers['Cache-Control']='no-store'
    return {k:v for k,v in _pro.items() if k!='archive'}

@router.get('/archive')
def gold_archive(response:Response):
    response.headers['Cache-Control']='no-store'
    return _pro.get('archive',[])
