"""Preserve every issued signal. Never infer a missing forecast from its outcome."""
import asyncio
import sqlite3
import time
from contextlib import closing
from pathlib import Path
from backend.btcmarket import coinbase_windows as candles
from . import STEP, journal


def setup(db):
    path = db.execute("PRAGMA database_list").fetchone()[2]
    if path:
        for source in [Path(path), Path(path).with_name("hourly-archive.sqlite3")]:
            target = Path(str(source)+".before-motor-report")
            if not source.exists() or target.exists():
                continue
            tmp = Path(str(target)+".tmp")
            with closing(sqlite3.connect(source.resolve().as_uri()+"?mode=ro",uri=True)) as src, closing(sqlite3.connect(tmp)) as out:
                src.backup(out)
                if out.execute("PRAGMA quick_check").fetchone()[0]!="ok":
                    raise ValueError("snapshot failed verification")
            tmp.replace(target)
    with db:
        db.execute("""CREATE TABLE IF NOT EXISTS close_review(
            t INTEGER PRIMARY KEY, original REAL, alternate REAL,
            verified REAL NOT NULL CHECK(verified>0), checked REAL NOT NULL,
            sources TEXT NOT NULL)""")


def unresolved(db,now):
    return db.execute("""SELECT c.t,c.final,v.final alternate,q.c quarter FROM calls c
        LEFT JOIN v6_calls v USING(t) LEFT JOIN quarters q USING(t)
        LEFT JOIN close_review a USING(t) WHERE a.t IS NULL AND c.t+1200<=?
        AND (c.final IS NULL OR c.final!=v.final) ORDER BY c.t""",(now,)).fetchall()


def record(db,row,prices,now):
    # Only accept a matching pair of independently obtained Coinbase bars.
    valid = [(key,v) for key,v in prices.items() if v and 0<v<float('inf')]
    for key,v in valid:
        matches = [k for k,p in valid if p==v]
        if len(matches)<2 or row["t"]+STEP>now:
            continue
        with db:
            db.execute("""INSERT OR IGNORE INTO close_review VALUES(?,?,?,?,?,?)""",
                       (row['t'],row['final'],row['alternate'],v,now,','.join(matches)))
        if row["final"] is None:
            journal.settle(db,row["t"],v,now)
        return True
    return False


async def reconcile(db,client):
    pending=unresolved(db,time.time())
    # Group nearby requests, leave the first and last minute free for live data.
    while pending:
        if not 65<time.time()%STEP<825:
            return 90
        start=pending[0]["t"]+STEP-60
        batch=[r for r in pending if r['t']+STEP<=start+240*60]
        end=batch[-1]['t']+STEP
        pending=pending[len(batch):]
        feeds={}
        for name,fn,args in [('advanced',candles.candles,(start,end,60)),
                             ('exchange',candles.exchange,(start,end))]:
            try:
                feeds[name]={r[0]+60:r[4] for r in await fn(client,*args)}
            except candles.RETRY_ERRORS:
                feeds[name]={}
            await asyncio.sleep(1)
        for row in batch:
            prices={k:d.get(row["t"]+STEP) for k,d in feeds.items()}
            record(db,row,dict(prices,quarter=row['quarter']),time.time())
    return 1800


def verified(db,start,end,now):
    if not db.execute("SELECT 1 FROM sqlite_master WHERE name='close_review'").fetchone():
        return {}
    return dict(db.execute("SELECT t,verified FROM close_review WHERE t>=? AND t<? AND checked<=?",
                           (start,end,now)).fetchall())


def summary(db,now):
    first=db.execute("SELECT first FROM experiment").fetchone()[0]
    last=int(now//STEP)*STEP
    n=(last-first)//STEP
    primary=db.execute("SELECT count(*) FROM calls WHERE t>=? AND t<?",(first,last)).fetchone()[0]
    backup=db.execute("""SELECT count(*) FROM recovery_calls r LEFT JOIN calls c USING(t)
                          WHERE c.t IS NULL AND r.t>=? AND r.t<?""",(first,last)).fetchone()[0]
    reviewed=db.execute("""SELECT count(*),count(original) FROM close_review""").fetchone()
    return dict(primary_absent=max(0,n-primary),backup=backup,absent=max(0,n-primary-backup),
                verified=reviewed[1],recovered=reviewed[0]-reviewed[1],
                pending=len(unresolved(db,now)),snapshot=True)
