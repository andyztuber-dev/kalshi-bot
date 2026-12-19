"""Prospective audit of 15-minute forecasts, never order execution.

One pre-close snapshot per ticker/minute. Immutable predictions, official
binary results only. Missing minutes are not retroactively reconstructed.
"""
import asyncio
import logging
import math
import time
import threading
from collections import defaultdict
from sqlalchemy import Table, Column, String, Float, Integer, JSON, MetaData, select, update, func
from sqlalchemy.exc import IntegrityError
from backend.models.database import engine, SessionLocal
from backend.btcmarket import live_forecast
from backend.btcmarket.hybrid_model import fetch_official_result
from backend.btcmarket.fees import trade_fee

log=logging.getLogger(__name__)
table=Table("btc_forward_audit_v1",MetaData(),
    Column("ticker",String,primary_key=True),
    Column("minute",Integer,primary_key=True),
    Column("captured_at",Float,nullable=False),
    Column("due",Float,index=True,nullable=False),
    Column("payload",JSON,nullable=False),
    Column("result",String,nullable=True),
    Column("checked_at",Float,nullable=True),
)
_initialized=False
_init_lock=threading.Lock()
_last=None

def ensure():
    global _initialized
    if not _initialized:
        with _init_lock:
            if not _initialized:
                table.create(engine,checkfirst=True)
                _initialized=True

def build_row(data, now):
    f=data.get("forecast")
    m=data.get("market")
    if not f or not m or not data.get("market_fresh") or not data.get("spot_fresh"):
        return None
    if f["ticker"]!=m["ticker"] or not data["opened"]<=now<data["close"] or not 0<=now-f["generated_at"]<=5:
        return None
    minute=int((now-data["opened"])/60)
    if not 0<=minute<=14:
        return None
    # One first valid snapshot in each minute; actual elapsed seconds always retained.
    probs={"gbm":f["gbm_yes"],"market":f["market_yes"]}
    if f.get("brti_yes") is not None:
        probs["brti"]=f["brti_yes"]
    learned=data.get("learned")
    if learned and learned["ticker"]==m["ticker"] and 0<=now-learned["generated_at"]<=20:
        probs["xgboost"]=learned["yes"]
    probs={k:v for k,v in probs.items() if math.isfinite(v) and 0<=v<=1}
    if not probs:
        return None
    return {"ticker":m["ticker"],"minute":minute,"captured_at":now,"due":data["close"],
            "payload":{"probabilities":probs,"elapsed_seconds":now-data["opened"],
                       "forecast_at":f["generated_at"],"learned_at":learned["generated_at"] if learned else None,
                       "spot":data.get("spot"),"strike":m.get("floor_strike"),
                       "yes_ask":float(m.get("yes_ask_dollars") or 0),
                       "no_ask":float(m.get("no_ask_dollars") or 0),
                       "context":data.get("context"),"regime":f.get("regime"),
                       "spot_source":data.get("spot_source"),"market_source":data.get("market_source")},
            "result":None,"checked_at":None}

def persist(row):
    global _report_cache
    ensure()
    with SessionLocal() as db:
        try:
            db.execute(table.insert().values(**row))
            db.commit()
            _report_cache=None
        except IntegrityError:
            db.rollback() # never overwrite forecasts

async def capture():
    global _last
    now=time.time()
    row=build_row(live_forecast.snapshot(),now)
    if not row:
        return
    key=(row["ticker"],row["minute"])
    if key==_last:
        return
    await asyncio.to_thread(persist,row)
    _last=key

def pending(now):
    ensure()
    with SessionLocal() as db:
        return list(db.execute(select(table.c.ticker).where(table.c.result.is_(None),
            table.c.due<now-60,(table.c.checked_at.is_(None))|(table.c.checked_at<now-300))
            .group_by(table.c.ticker).order_by(func.min(table.c.due)).limit(10)).scalars())

def reconcile(ticker,result):
    global _report_cache
    ensure()
    with SessionLocal() as db:
        values={"checked_at":time.time()}
        if result in ("yes","no"): values["result"]=result
        db.execute(update(table).where(table.c.ticker==ticker,table.c.result.is_(None)).values(**values))
        db.commit()
        if result in ("yes","no"):
            _report_cache=None

async def settle():
    for ticker in await asyncio.to_thread(pending,time.time()):
        try:
            result=await fetch_official_result(ticker)
        except Exception:
            log.warning("Official audit result unavailable for %s",ticker)
            result=None
        await asyncio.to_thread(reconcile,ticker,result)

def wilson(correct,n):
    if not n:
        return None
    p=correct/n; z=1.96; den=1+z*z/n
    center=(p+z*z/(2*n))/den
    half=z*math.sqrt(p*(1-p)/n+z*z/(4*n*n))/den
    return [max(0.,center-half),min(1.,center+half)]


def summarize(rows):
    """Same-minute, same-contract market comparisons; one hypothetical contract per row."""
    stats=defaultdict(lambda:{"count":0,"correct":0,"brier_sum":0.0,
        "matched":0,"market_correct":0,"market_brier":0.0,"matched_model_brier":0.0,
        "cost":0.0,"pnl":0.0,"stress_cost":0.0,"stress_pnl":0.0,"fills":0,"stress_fills":0,
        "bins":defaultdict(lambda:{"samples":0,"p":0.0,"y":0})})
    for r in rows:
        if r["result"] not in ("yes","no"):continue
        y=int(r["result"]=="yes")
        payload=r["payload"]
        probs=payload["probabilities"]
        market=probs.get("market")
        for model,p in probs.items():
            if not isinstance(p,(int,float)) or not math.isfinite(p) or not 0<=p<=1:continue
            x=stats[(model,r["minute"])]
            x["count"]+=1
            x["correct"]+=int((p>=.5)==bool(y))
            x["brier_sum"]+=(p-y)**2
            if isinstance(market,(int,float)) and math.isfinite(market) and 0<=market<=1:
                x["matched"]+=1
                x["market_correct"]+=int((market>=.5)==bool(y))
                x["market_brier"]+=(market-y)**2
                x["matched_model_brier"]+=(p-y)**2
            b=x["bins"][min(9,int(p*10))]
            b["samples"]+=1;b["p"]+=p;b["y"]+=y
            # Historical simulation only, quoted asks not executed fills. Separate horizons.
            # Fee series KXBTC15M verified quadratic multiplier 1.
            ask=payload.get("yes_ask" if p>=.5 else "no_ask")
            if isinstance(ask,(int,float)) and math.isfinite(ask) and 0<ask<1:
                cost=ask+trade_fee(1,ask)
                payout=int((p>=.5)==bool(y))
                x["fills"]+=1;x["cost"]+=cost;x["pnl"]+=payout-cost
                stressed=round(ask+.02,4)
                if stressed<1:
                    cost2=stressed+trade_fee(1,stressed)
                    x["stress_fills"]+=1;x["stress_cost"]+=cost2;x["stress_pnl"]+=payout-cost2
    return [{"model":m,"minute":n,"samples":x["count"],"accuracy":x["correct"]/x["count"],
        "accuracy_interval_95":wilson(x["correct"],x["count"]),"brier":x["brier_sum"]/x["count"],
        "matched_market_samples":x["matched"],"market_accuracy_matched":x["market_correct"]/x["matched"] if x["matched"] else None,
        "brier_improvement_matched":(x["market_brier"]-x["matched_model_brier"])/x["matched"] if x["matched"] else None,
        "simulation":{"quoted_contracts":x["fills"],"net_pnl":x["pnl"] if x["fills"] else None,
                      "net_roi":x["pnl"]/x["cost"] if x["cost"] else None,
                      "stress_contracts":x["stress_fills"],"stress_roi":x["stress_pnl"]/x["stress_cost"] if x["stress_cost"] else None},
        "calibration":[{"bin":i,"samples":b["samples"],"predicted_yes":b["p"]/b["samples"],"observed_yes":b["y"]/b["samples"]} for i,b in sorted(x["bins"].items())]}
        for (m,n),x in sorted(stats.items())]


_report_cache=None
_report_at=0
_report_lock=threading.Lock()

def report():
    global _report_cache,_report_at
    ensure()
    with _report_lock:
        if _report_cache is not None and time.time()-_report_at<30:
            return _report_cache
        with SessionLocal() as db:
            rows=db.execute(select(table).where(table.c.due>time.time()-30*86400)
                            .order_by(table.c.due.desc(),table.c.minute.desc())).mappings().all()
        _report_cache={"status":"prospective","days":30,"contracts":len({r["ticker"] for r in rows}),
                "snapshots":len(rows),"settled":sum(r["result"] in ("yes","no") for r in rows),
                "metrics":summarize(rows),"simulation":True,
                "simulation_assumptions":"One hypothetical contract at recorded ask per model and minute. Estimated quadratic taker fee multiplier 1; stress adds 2 cents. No execution or guaranteed fills. Compare horizons separately."}
        _report_at=time.time()
        return _report_cache
