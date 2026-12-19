"""Single, low-priority collector for a strictly prospective Coinbase comparison."""
import asyncio
import json
import logging
import math
import os
import time
from collections import deque

from sqlalchemy import create_engine

from . import ROOT, STEP, BOOK_TARGET
from . import coinbase, depth, journal, models
from .models import DAY

log = logging.getLogger("coinbase.v5")


def boundary(t):
    return int(t//STEP)*STEP


class Experiment:
    def __init__(self,db,source,client):
        self.db,self.source,self.client = db,source,client
        self.models = self.annual = self.net = None
        self.books = deque(maxlen=80)
        self.state = {"training":"loading","annual":"loading","depth":"collecting"}
        self.errors = {}
        self.first = db.execute("SELECT first FROM experiment").fetchone()[0]

    def snapshot(self):
        now = time.time()
        data = journal.summarize(self.db,now)
        data.update(self.state,updated=now, issues=list(self.errors),
                    latest_book=self.books[-1][0] if self.books else None,
                    depth_samples=len(self.books))
        return data

    async def run(self,key,fn,interval=10):
        # One slow source must not hold up an opening forecast or a heartbeat.
        while True:
            wait = interval
            try:
                wait = await fn() or interval
                self.errors.pop(key,None)
            except Exception as exc:
                if self.errors.get(key)!=type(exc).__name__:
                    log.warning("V5 %s: %s",key,type(exc).__name__)
                self.errors[key] = type(exc).__name__
                if getattr(getattr(exc,"response",None),"status_code",None)==429:
                    wait = 30
            await asyncio.sleep(max(.25,wait))

    async def publish(self):
        temp = ROOT/"status.tmp"
        temp.write_text(json.dumps(self.snapshot(),allow_nan=False))
        temp.replace(ROOT/"status.json")
        return 3

    async def train(self):
        now = time.time()
        cutoff = int(now//60)*60
        self.state["training"] = "loading" if self.models is None else "refresh"
        rows = await asyncio.to_thread(journal.read_candles,self.source,cutoff-32*DAY,cutoff)
        if len(rows)<32000:
            self.state["training"] = "history"
            return 90
        fitted = await asyncio.to_thread(models.train,rows,cutoff)
        self.models = fitted
        self.state.update(training="ready",trained=cutoff,training_n=fitted.samples)
        log.info("V5 fitted on %s completed BTC-USD periods",fitted.samples)
        # Daily, well away from the first-minute issue deadline.
        return DAY - (time.time()-600)%DAY

    def quarters(self,start,end):
        return [tuple(r) for r in self.db.execute(
            "SELECT * FROM quarters WHERE t>=? AND t<? ORDER BY t",(start,end))]

    async def backfill(self):
        t = boundary(time.time())
        a,b,n = self.db.execute("SELECT min(t),max(t),count(*) FROM quarters").fetchone()
        self.state["annual_n"] = n
        # Fill recent gaps first, then work backwards at <= one call per second.
        if b is None or b<t-STEP:
            end = t
            begin = max(b+STEP if b is not None else 0,t-348*STEP)
        elif a>t-366*DAY:
            end,begin = a,a-348*STEP
        else:
            if self.annual is None or t-self.state.get("annual_trained",0)>=7*DAY:
                yr = self.quarters(t-366*DAY,t)
                self.annual = await asyncio.to_thread(models.train_year,yr,t)
                self.state.update(annual="ready",annual_trained=t)
            self.db.execute("DELETE FROM quarters WHERE t<?",(t-368*DAY,))
            self.db.commit()
            return max(3,t+STEP+6-time.time())
        rows = await coinbase.candles(self.client,begin,end,STEP)
        if not rows:
            return 12
        with self.db:
            self.db.executemany("INSERT OR IGNORE INTO quarters VALUES(?,?,?,?,?,?)",rows)
        return 1

    async def opening(self):
        now = time.time()
        t = boundary(now)
        if (t<self.first or now>=t+60 or
                self.db.execute("SELECT 1 FROM calls WHERE t=?",(t,)).fetchone()):
            return max(1,min(10,t+STEP+1-now))
        if self.models is None or now<t+2:
            return 1
        # Coinbase may publish its closed candle a few seconds into the quarter.
        # Recheck the timestamp after I/O, feature construction and inference.
        recent = await coinbase.candles(self.client,t-300*60,t,60)
        if len(recent)<241 or recent[-1][0]!=t-60:
            return 3
        cached = await asyncio.to_thread(journal.read_candles,self.source,t-2*DAY,t-300*60)
        candles = cached+recent
        q = self.quarters(t-2*DAY,t-STEP)
        last = recent[-15:]
        if len(last)==15 and last[0][0]==t-STEP:
            q.append((t-STEP,last[0][1],max(r[2] for r in last),min(r[3] for r in last),
                      last[-1][4],sum(r[5] for r in last)))
        data = await asyncio.to_thread(self.models.predict,candles,t,self.annual,q)
        book = depth.sequence(self.books,t)
        if book and self.net is not None:
            try:
                p = await asyncio.to_thread(depth.predict,self.net,book)
                if math.isfinite(p):
                    data["depth"] = p
            except Exception:
                log.exception("Depth trial unavailable")
        data["evidence"] = journal.evidence(self.db,data,t)
        if journal.save(self.db,t,time.time(),data,book):
            log.info("V5 fixed window stored %s",t)
        return 3

    async def match(self):
        # Read the stored baseline only AFTER the independent forecast is fixed.
        now = time.time()
        rows = self.db.execute("SELECT t FROM calls WHERE base IS NULL AND t>=? ORDER BY t DESC LIMIT 12",
                               (now-2*DAY,)).fetchall()
        for row in rows:
            t = row["t"]
            payload = await asyncio.to_thread(journal.read_base,self.source,t)
            journal.attach(self.db,t,payload)
        return 4 if now%STEP<90 else min(90,max(2,boundary(now)+STEP+6-now))

    async def settle(self):
        now = time.time()
        due = self.db.execute("SELECT t FROM calls WHERE final IS NULL AND t+900+10<=? ORDER BY t DESC LIMIT 10",
                              (now,)).fetchall()
        if not due:
            return min(60,max(2,boundary(now)+STEP+11-now))
        for item in due:
            t = item["t"]
            rows = await coinbase.candles(self.client,t,t+STEP,60)
            if rows and rows[-1][0]==t+STEP-60:
                journal.settle(self.db,t,rows[-1][4],time.time())
            if len(due)>1:
                await asyncio.sleep(1)
        return 15

    async def collect(self):
        # A sequence is useful only just BEFORE the forecast, never afterwards.
        now = time.time()
        until = boundary(now)+STEP-now
        if until>210:
            return until-210
        sample = depth.parse(await coinbase.book(self.client),time.time())
        if not self.books or sample[0]>self.books[-1][0]:
            self.books.append(sample)
            self.state["book_at"] = sample[0]
        return 3.5

    async def train_depth(self):
        n = self.db.execute("SELECT count(*) FROM calls WHERE final IS NOT NULL AND book IS NOT NULL").fetchone()[0]
        if n<BOOK_TARGET:
            return 600
        records = [(r[0],r[1]>json.loads(r[2])["reference"]) for r in self.db.execute(
            "SELECT book,final,data FROM calls WHERE book IS NOT NULL AND final IS NOT NULL ORDER BY t DESC LIMIT 4000")]
        self.state["depth"] = "training"
        run = await asyncio.to_thread(depth.fit,records[::-1])
        self.net = run["model"] if run else None
        self.state.update(depth="trial" if self.net is not None else "validation",
                          depth_test=run["n"] if run else 0)
        return DAY

    async def serve(self):
        await asyncio.gather(*(self.run(key,fn,retry) for key,fn,retry in [
            ("signal",self.opening,3),("baseline",self.match,8),("results",self.settle,20),
            ("training",self.train,90),("annual",self.backfill,20),("book",self.collect,5),
            ("depth",self.train_depth,1800),("status",self.publish,3)]))


async def main():
    ROOT.mkdir(parents=True,exist_ok=True)
    with (ROOT/"worker.lock").open("w") as lock:
        if os.name=="posix":
            import fcntl
            fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        source = create_engine(os.environ.get("DATABASE_URL") or "sqlite:///./tradingbot.db",
                               pool_pre_ping=True)
        db = journal.init(ROOT/"journal.sqlite3",time.time())
        async with coinbase.client() as client:
            await Experiment(db,source,client).serve()


if __name__=="__main__":
    logging.basicConfig(level=logging.INFO)
    logging.getLogger("httpx").setLevel(logging.WARNING)
    if hasattr(os,"nice"):
        os.nice(5)
    asyncio.run(main())
