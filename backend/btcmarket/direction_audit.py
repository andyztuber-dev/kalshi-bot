"""Read-only metrics and settlement of rolling BTC-USD forecasts, not orders."""
import time
import math
from datetime import timedelta
from sqlalchemy import select,update
from backend.models.database import SessionLocal
from backend.btcmarket import candles

def table():
    from backend.api.btc_routes import _hybrid_log,_hybrid_table
    _hybrid_table()
    return _hybrid_log

def settle():
    now=time.time()
    prices={c["time"]+60:c["close"] for c in candles.get_cached_candles(60,timedelta(days=7))
            if c["time"]+60<=now and c["volume"]>0 and c["close"]>0}
    t=table()
    with SessionLocal() as db:
        rows=db.execute(select(t).where(t.c.ticker.like("BTCUSD-15M-%"),
            t.c.outcome=="pending",t.c.due<=now,t.c.due>=now-7*86400)).mappings().all()
        for r in rows:
            p=r["response"];final=prices.get(r["due"])
            if final is None:continue
            actual=final>p["reference_price"]
            predicted=p["prediction"]["up"]>=50
            db.execute(update(t).where(t.c.ticker==r["ticker"],t.c.outcome=="pending")
                .values(final_price=final,outcome="correct" if actual==predicted else "incorrect"))
        db.commit()

def summarize(rows):
    def metrics(group):
        count=correct=0;brier=0
        for r in group:
            p=r["response"]
            if r["final_price"] is None or r["outcome"] not in ("correct","incorrect"):continue
            prob=float(p["prediction"]["up"])/100
            if not math.isfinite(prob) or not 0<=prob<=1:continue
            y=int(r["final_price"]>p["reference_price"])
            count+=1;correct+=int((prob>=.5)==bool(y));brier+=(prob-y)**2
        return {"samples":count,"accuracy":correct/count if count else None,
                "brier":brier/count if count else None,"neutral_brier":.25,
                "better_than_neutral": brier/count<.25 if count else None}
    # Exclude legacy ticker-keyed predictions, late/stale and malformed forecasts.
    valid=[]
    for r in rows:
        p=r["response"]
        try:
            reference=float(p["reference_time"]);due=float(r["due"]);generated=float(p["generated_at"])
            if not r["ticker"].startswith("BTCUSD-15M-") or due-reference!=900 or not reference<=generated<reference+60:continue
            valid.append(r)
        except (KeyError,ValueError,TypeError):continue
    nonoverlap=[r for r in valid if int(r["response"]["reference_time"])%900==0]
    return {"status":"ok","simulation":True,"records":len(valid),
            "rolling":metrics(valid),"nonoverlapping":metrics(nonoverlap),
            "pending":sum(r["outcome"]=="pending" for r in valid),
            "note":"Overlapping windows are descriptive; fixed 15-minute grid reduces overlap, but serial dependence remains."}

def report():
    t=table()
    with SessionLocal() as db:
        rows=db.execute(select(t).where(t.c.ticker.like("BTCUSD-15M-%"),
            t.c.due>=time.time()-30*86400)).mappings().all()
    return summarize(rows)
