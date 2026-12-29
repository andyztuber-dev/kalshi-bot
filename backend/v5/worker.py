"""Single, low-priority collector for a strictly prospective Coinbase comparison."""
import asyncio
import json
import logging
import math
import os
import time
import sys
from collections import deque

from sqlalchemy import create_engine

from backend.btcmarket import coinbase_windows as windows
from . import ROOT, STEP, BOOK_TARGET, display_cache
from . import coinbase, depth, journal, models, parallel, recovery, adaptive, sequence, v6, paired_audit, hour_selector, weighted_hour, historical_hour, v7
from .models import DAY
from . import quality

log = logging.getLogger("coinbase.v5")


def boundary(t):
    return int(t//STEP)*STEP


def training_cutoff(rows, end):
    # A restart during an outage must not make the previous complete day unusable.
    # Retain the *true* cutoff so the existing two-day model expiry still applies.
    valid = {r[0] for r in windows.clean(rows,end-3*DAY,end,60)}
    for stop in range(boundary(end),end-2*DAY,-STEP):
        if all(t in valid for t in range(stop-(windows.V5_BARS+15)*60,stop,60)):
            return end if end-stop < STEP else stop
    return None


class Experiment:
    def __init__(self,db,source,client):
        self.db,self.source,self.client = db,source,client
        self.models = self.annual = self.net = self.hour = None
        self.trial = None
        self.sequence_model = None
        self.sequence_input = None
        self.books = deque(maxlen=80)
        self.v6 = None
        self.microstructure = None
        try:
            from . import microstructure
            self.microstructure = microstructure.Experiment(db)
        except Exception:
            log.exception("Isolated microstructure challenger unavailable")
        hour_selector.init(db)
        weighted_hour.init(db)
        historical_hour.init(db)
        self.quality_ready=False
        try:
            quality.setup(db)
            self.quality_ready=True
        except Exception:
            log.exception("Snapshot unavailable, skipping reconciliation")
        self.v7_ready = False
        try:
            v7.init(db)
            self.v7_ready = True
        except Exception:
            log.exception("V7 backup or initialization failed")
        try:
            self.v6 = v6.Experiment(db,source,self.books)
        except Exception:
            log.exception("V6 initialization unavailable")
        self.state = {"training":"loading","annual":"loading","depth":"collecting",
                      "hour_model":"loading"}
        self.errors = {}
        self.next_check = {}
        self.first = db.execute("SELECT first FROM experiment").fetchone()[0]

    def snapshot(self):
        now = time.time()
        data = journal.summarize(self.db,now)
        try:
            data["trials"] = parallel.summary(self.db,now,journal.side,journal.outcome)
            data["adaptive"] = adaptive.summarize(self.db,now)
        except Exception:
            log.exception("Optional comparison report unavailable")
        try:
            if self.v6 is not None:
                data["v6"] = self.v6.summary(now)
        except Exception:
            log.exception("V6 report unavailable")
        try:
            data["paired_audit"] = paired_audit.summarize(self.db,now)
        except Exception:
            log.exception("Paired audit unavailable")
        try:
            data["hour_selector"] = hour_selector.summary(self.db,now)
        except Exception:
            log.exception("Hourly selector report unavailable")
        try:
            data["weighted_hour"] = weighted_hour.summary(self.db,now)
        except Exception:
            log.exception("Weighted hourly selector report unavailable")
        try:
            data["historical_hour"] = historical_hour.summary(self.db,now)
        except Exception:
            log.exception("Historical hourly selector report unavailable")
        if self.v7_ready:
            try:
                data["v7"] = v7.summary(self.db, now)
            except Exception:
                log.exception("V7 comparison unavailable")
        if self.quality_ready:
            try:
                data["quality"]=quality.summary(self.db,now)
            except Exception:
                log.exception("Quality summary unavailable")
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
        display_cache.publish(ROOT,self.snapshot())
        if time.monotonic()>=getattr(self,"next_space_check",0):
            self.next_space_check=time.monotonic()+300
            space=display_cache.usage(ROOT)
            if space["alert"]:
                log.warning("Storage alert: %.2f%% occupied, %d bytes available",space["percent"],space["free"])
        return .75 if time.time()%STEP<10 else 3

    async def train(self):
        now = time.time()
        cutoff = int(now//60)*60
        self.state["training"] = "loading" if self.models is None else "refresh"
        rows = await asyncio.to_thread(journal.read_candles,self.source,cutoff-32*DAY,cutoff)
        cutoff = training_cutoff(rows,cutoff)
        if len(rows)<32000 or cutoff is None:
            self.state["training"] = "history"
            return 90
        if self.models is None or self.models.asof != cutoff:
            fitted = await asyncio.to_thread(models.train,rows,cutoff)
            self.models = fitted
            self.state.update(trained=cutoff,training_n=fitted.samples)
            log.info("V5 fitted on %s completed BTC-USD periods",fitted.samples)
        self.state["training"] = "ready"
        if self.trial is None or self.trial.asof != cutoff:
            try:
                self.trial = await asyncio.to_thread(parallel.train,rows,cutoff)
                self.state.update(trial_model="ready",trial_samples=self.trial.samples)
            except Exception:
                self.state["trial_model"] = "unavailable"
                log.exception("Parallel trial training unavailable")
        # Secondary training cannot replace or prevent use of a fitted primary.
        if self.hour is None or self.hour.asof != cutoff:
            try:
                self.hour = await asyncio.to_thread(recovery.HourModel,rows,cutoff)
                self.state.update(hour_model="ready",hour_validation=self.hour.validation)
            except Exception:
                self.hour = None
                self.state.update(hour_model="unavailable",hour_validation=None)
                log.exception("V5 recovery training unavailable")
                return 900
        if self.state.get("trial_model")=="unavailable":
            return 900
        # Daily, well away from the first-minute issue deadline.
        if now-cutoff >= STEP:
            return 900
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

    async def observe(self, end):
        rows,source = await windows.minutes(self.client,end,windows.V5_BARS,
                                             primary=coinbase.candles,count=300)
        previous = self.state.get("coverage")
        if previous is None or previous["through"] <= end:
            self.state["coverage"] = windows.coverage(rows,end,source)
        return rows

    async def monitor(self):
        # Keep recovery visible between opening attempts, including after a restart.
        now = time.time()
        end = int(now//60)*60
        if now < end+6:
            return end+6-now
        if self.state.get("coverage",{}).get("through") != end:
            await self.observe(end)
        return max(1,end+66-time.time())

    async def opening(self):
        now = time.time()
        t = boundary(now)
        if (t<self.first or now>=t+60 or
                self.db.execute("""SELECT 1 FROM calls WHERE t=?
                    UNION ALL SELECT 1 FROM recovery_calls WHERE t=?""",(t,t)).fetchone()):
            return max(1,min(10,t+STEP+1-now))
        if self.models is None or now<t+2:
            return 1
        # Coinbase may publish its closed candle a few seconds into the quarter.
        # Recheck the timestamp after I/O, feature construction and inference.
        try:
            recent = await self.observe(t)
        except windows.RETRY_ERRORS:
            recent = []
        if windows.streak(recent,t)<windows.V5_BARS:
            # Only exact closed, positive-volume Coinbase minutes; never forward-fill.
            cached_rows = await asyncio.to_thread(journal.read_candles,self.source,t-300*60,t)
            merged=windows.clean(cached_rows+recent,t-300*60,t,60)
            if windows.streak(merged,t)>windows.streak(recent,t):
                recent=merged
                self.state["coverage"]=windows.coverage(recent,t,"coinbase_cache")
        n = windows.streak(recent,t)
        if n < windows.V5_BARS:
            if n >= recovery.MINUTES and self.hour is not None:
                # Give a late primary bar one more chance to arrive before fixing
                # a different model for the entire interval.
                if now < t+6:
                    return 3
                data = await asyncio.to_thread(self.hour.predict,recent[-recovery.MINUTES:],t)
                if journal.save_recovery(self.db,t,time.time(),data):
                    log.info("V5 recovery window stored %s",t)
            return 15 if n else 3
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
            self.sequence_input = (t,recent,data["reference"])
            # The primary signal is already committed. Optional work never gates it.
            trial = self.trial
            if trial is not None:
                try:
                    ref = data["reference"]
                    scores = await asyncio.to_thread(trial.predict,recent,t,ref)
                    level = parallel.imbalance(book)
                    if parallel.save(self.db,t,time.time(),trial.asof,ref,scores,level):
                        parallel.combine(self.db,t,time.time())
                        log.info("Parallel Coinbase scores fixed %s",t)
                except Exception:
                    log.exception("Optional Coinbase scores unavailable")
        return 3

    async def adapt(self):
        now=time.time()
        t=boundary(now)
        # Allow the existing opening calculations to finish, without gating them.
        if now<t+3:
            return t+3-now
        if now>=t+60 or self.db.execute("SELECT 1 FROM adaptive_calls WHERE t=?",(t,)).fetchone():
            return max(1,t+STEP+3-now)
        row=self.db.execute("SELECT * FROM calls WHERE t=?",(t,)).fetchone()
        if not row:
            if now<t+55:
                return .5
            return max(1,t+STEP+3-now)
        d=json.loads(row["data"])
        raw={"v5":d["v5"]}
        if "depth" in d:
            raw["depth"]=d["depth"]
        trial=self.db.execute("SELECT * FROM trial_calls WHERE t=? AND made<=?",(t,now)).fetchone()
        if trial:
            raw.update(xgb=trial["xgb"],pressure=trial["pressure"])
        payload=None
        try:
            p=await asyncio.wait_for(asyncio.to_thread(journal.read_base,self.source,t),timeout=4)
            if isinstance(p,str):
                p=json.loads(p)
            if (journal.check_base(p,t,d["reference"]) is not None and p.get("status")=="ok"
                    and p.get("horizon_seconds")==STEP and p["generated_at"]<=time.time()):
                payload=p
                raw["hybrid"]=journal.check_base(p,t,d["reference"])
        except Exception:
            log.warning("Adaptive hybrid input temporarily unavailable")
        if now<t+20 and (not payload or (self.trial is not None and not trial)):
            return .5
        context={"regime":"unknown","trend":"unknown"}
        try:
            cache=self.sequence_input
            candles=cache[1] if cache and cache[0]==t else await asyncio.to_thread(
                journal.read_candles,self.source,t-241*60,t)
            refs={int(r[0])+60:float(r[4]) for r in windows.clean(candles,t-241*60,t,60)
                  if (int(r[0])+60)%STEP==0}
            val=sequence.inputs(refs,t) if refs.get(t)==d["reference"] else None
            if val is not None:
                x,context=val
                if self.sequence_model and self.sequence_model["asof"]<=t:
                    raw.update(await asyncio.to_thread(sequence.predict,self.sequence_model["weights"],x))
        except Exception:
            log.exception("Optional sequence inference unavailable")
        if adaptive.save(self.db,t,time.time(),raw,context,adaptive.read_flow(payload),clock=time.time):
            log.info("Adaptive Coinbase scores fixed %s",t)
        return max(1,t+STEP+3-time.time())

    async def train_sequence(self):
        path=ROOT/"sequence.json"
        if self.sequence_model is None:
            try:
                self.sequence_model=json.loads(path.read_text())
            except (OSError,ValueError):
                self.sequence_model=sequence.seed()
        self.state["sequence_validation"]={k:self.sequence_model[k] for k in ("asof","samples","validation")}
        now=time.time()
        if now-self.sequence_model["asof"]<7*DAY:
            return 3600
        if self.models is None or not 180<=now%STEP<=550:
            return 90
        # A separate, low-priority process releases Torch memory after fitting.
        process=await asyncio.create_subprocess_exec(sys.executable,"-m","backend.v5.sequence_retrain")
        try:
            code=await asyncio.wait_for(process.wait(),140)
        finally:
            if process.returncode is None:
                process.kill()
                await process.wait()
        if code==0:
            fitted=json.loads(path.read_text())
            if fitted["asof"]>self.sequence_model["asof"]:
                self.sequence_model=fitted
                self.state["sequence_validation"]={k:fitted[k] for k in ("asof","samples","validation")}
            return 3600
        return 1800

    async def match(self):
        # Read the stored baseline only AFTER the independent forecast is fixed.
        now = time.time()
        rows = self.db.execute("SELECT t FROM calls WHERE base IS NULL AND t>=? ORDER BY t DESC LIMIT 12",
                               (now-2*DAY,)).fetchall()
        for row in rows:
            t = row["t"]
            payload = await asyncio.to_thread(journal.read_base,self.source,t)
            # Timestamp after I/O. An on-time original read late can still be
            # compared, but cannot create a retrospective blend.
            observed = time.time()
            if journal.attach(self.db,t,payload,observed_at=observed):
                log.info("V5 + Coinbase hybrid fixed window stored %s",t)
                try:
                    parallel.combine(self.db,t,observed)
                except Exception:
                    log.exception("Optional ensemble unavailable")
        if now%STEP<7:
            return .5
        return 4 if now%STEP<90 else min(90,max(.25,boundary(now)+STEP+2.5-now))

    async def settle(self):
        now = time.time()
        due = [r["t"] for r in self.db.execute(
            """SELECT t FROM (SELECT t FROM calls WHERE final IS NULL
               UNION ALL SELECT t FROM recovery_calls WHERE final IS NULL)
               WHERE t+900+10<=? ORDER BY t DESC""",(now,))
               if self.next_check.get(r["t"],0)<=now][:4]
        if not due:
            return min(15,max(2,boundary(now)+STEP+11-now))
        error = None
        for t in due:
            self.next_check[t] = now+windows.retry_delay(now-t-STEP)
            try:
                rows,_ = await windows.minutes(self.client,t+STEP,1,primary=coinbase.candles)
            except windows.RETRY_ERRORS as exc:
                error = exc
                continue
            if rows:
                journal.settle(self.db,t,rows[-1][4],time.time())
                self.next_check.pop(t,None)
                with self.db:
                    self.db.execute("""UPDATE v6_calls SET final=(SELECT final FROM calls WHERE t=?),
                        checked=(SELECT checked FROM calls WHERE t=?) WHERE t=? AND final IS NULL
                        AND EXISTS(SELECT 1 FROM calls WHERE t=? AND final IS NOT NULL)""",(t,t,t,t))
        if error is not None:
            raise error
        return 5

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
        cutoff=time.time()
        rows=list(reversed(self.db.execute(
            """SELECT book,final,data,t,checked FROM calls WHERE book IS NOT NULL AND final IS NOT NULL
               AND checked<=? AND t+900<=? ORDER BY t DESC LIMIT 4000""",(cutoff,cutoff)).fetchall()))
        records=[(r["book"],r["final"]>json.loads(r["data"])["reference"]) for r in rows]
        metadata=[(r["t"],r["checked"],json.loads(r["data"])["v5"]) for r in rows]
        self.state["depth"] = "training"
        run = await asyncio.to_thread(depth.fit,records,metadata)
        self.net = run["model"] if run else None
        self.state.update(depth="trial" if self.net is not None else "validation",
                          depth_test=run["n"] if run else 0,
                          depth_validation={k:v for k,v in run.items() if k!="model"} if run else None)
        return DAY

    async def open_v6(self):
        return await self.v6.open(self.sequence_input)

    async def select(self, module):
        now = time.time()
        t = boundary(now)
        if now<t+4:
            return t+4-now
        if now>=t+60 or module.open_call(self.db,now,clock=time.time):
            return max(.25,t+STEP+4-time.time())
        return .5 if now<t+10 else 1

    async def train_balanced(self):
        path=ROOT/"balanced.json"
        if path.exists():
            fitted=json.loads(path.read_text())
            self.v6.balanced=fitted
            self.state["balanced_fit"]={k:fitted[k] for k in ("asof","n","test")}
            if time.time()-fitted["asof"]<7*DAY:
                return 1800
        if (not 75<=time.time()%STEP<=590 or self.models is None or
                self.state.get("annual_n",0)<2000 or self.state.get("depth")=="training"):
            return 25
        proc=await asyncio.create_subprocess_exec(sys.executable,"-m","backend.v5.balanced_fit")
        try:
            code=await asyncio.wait_for(proc.wait(),160)
        finally:
            if proc.returncode is None:
                proc.kill()
                await proc.wait()
        if code:
            self.state["balanced_error"]="fit_failed"
            return 1800
        self.state.pop("balanced_error",None)
        return 1

    async def archive_hours(self):
        from . import history_panel
        return await asyncio.to_thread(history_panel.freeze,ROOT,time.time())

    async def delayed_tick(self):
        from . import delayed
        return await delayed.tick(self)

    async def serve(self):
        await asyncio.gather(*(self.run(key,fn,retry) for key,fn,retry in [
            ("signal",self.opening,3),("delayed",self.delayed_tick,5),("daily_archive",self.archive_hours,15),("baseline",self.match,8),("results",self.settle,20),
            ("coverage",self.monitor,15),("training",self.train,90),("annual",self.backfill,20),("book",self.collect,5),
            ("depth",self.train_depth,1800),("adaptive",self.adapt,5),("sequence",self.train_sequence,90),("status",self.publish,3),("hour_selector",lambda:self.select(hour_selector),3),("weighted_hour",lambda:self.select(weighted_hour),3),
            ("historical_hour",lambda:self.select(historical_hour),3),
            ] + ([("review",lambda:quality.reconcile(self.db,self.client),300)] if self.quality_ready else [])
            + ([("v7",lambda:self.select(v7),3)] if self.v7_ready else [])
            + ([("microstructure_train",self.microstructure.train,90),("microstructure_open",self.microstructure.open,3)] if self.microstructure else []) + ([("balanced",self.train_balanced,600),("v6",self.open_v6,3),("v6_collect",self.v6.collect,15),
            ("v6_results",self.v6.settle,20),("v6_train",self.v6.train,120)] if self.v6 else [])))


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
