"""API routes for the KXBTC15M market data module: candles, live market, and orderbook history."""
from datetime import timedelta

import httpx
from fastapi import APIRouter

from backend.btcmarket import candles as candles_mod
from backend.btcmarket import kalshi_poll, coinbase_windows as windows

router = APIRouter(prefix="/api/btc", tags=["btc"])

HISTORY_RANGES = {
    "1h": timedelta(hours=1),
    "1d": timedelta(days=1),
    "1w": timedelta(days=7),
    "1m": timedelta(days=30),
}


@router.get("/candles")
async def get_candles(interval: str = "1m", lookback: str = "1d"):
    """
    OHLCV candles for the BTC candlestick chart.
    interval: 1m | 5m | 15m | 1h | 6h | 1d (candle width)
    lookback: 1d | 3d | 1w | 1m (how far back to fetch, ending now)
    """
    if interval not in candles_mod.INTERVAL_SECONDS:
        interval = "1m"
    if lookback not in candles_mod.LOOKBACK_TIMEDELTA:
        lookback = "1d"
    return await candles_mod.get_candles(interval, lookback)


@router.get("/market")
async def get_market():
    """The currently-open KXBTC15M market, plus the most recent recorded snapshot."""
    market = await kalshi_poll.get_current_market()
    if not market:
        return {"market": None}

    return {
        "market": {
            "ticker": market.get("ticker"),
            "event_ticker": market.get("event_ticker"),
            "title": market.get("title"),
            "floor_strike": market.get("floor_strike"),
            "open_time": market.get("open_time"),
            "close_time": market.get("close_time"),
            "yes_bid": float(market.get("yes_bid_dollars", 0) or 0),
            "yes_ask": float(market.get("yes_ask_dollars", 0) or 0),
            "no_bid": float(market.get("no_bid_dollars", 0) or 0),
            "no_ask": float(market.get("no_ask_dollars", 0) or 0),
            "volume": float(market.get("volume_fp", 0) or 0),
            "rules_primary": market.get("rules_primary"),
        }
    }


@router.get("/history")
async def get_history(range: str = "1d"):
    """Recorded yes/no probability history: real backfilled candlestick data plus live 1Hz snapshots."""
    lookback = HISTORY_RANGES.get(range, HISTORY_RANGES["1d"])
    return kalshi_poll.get_recent_snapshots(lookback)


@router.get("/kalshi-candles")
async def get_kalshi_candles(range: str = "1d"):
    """Real OHLC candlesticks of the KXBTC15M YES price, stitched across rotating 15-min windows."""
    from backend.btcmarket import kalshi_history
    lookback = HISTORY_RANGES.get(range, HISTORY_RANGES["1d"])
    return kalshi_history.get_kxbtc_candles(lookback)


@router.get("/signal")
async def get_signal():
    """
    Model-vs-market read for the currently-open KXBTC15M window: a driftless-GBM
    probability that BTC settles at/above the strike, estimated from realized
    volatility of recent 1-minute candles, compared against the live orderbook price.
    """
    from backend.btcmarket import model as model_mod
    from dataclasses import asdict

    signal = await model_mod.generate_btc_signal()
    if not signal:
        return {"signal": None}
    return {"signal": asdict(signal)}

import asyncio
import time
import logging

_hybrid_lock = asyncio.Lock()
_hybrid_model = None
_hybrid_trained_at = 0
_flow_model = None
_flow_report = None
from sqlalchemy import Table, Column, String, Float, JSON, MetaData, select, update
from backend.models.database import engine, SessionLocal

_hybrid_log = Table("btc_hybrid_predictions", MetaData(),
    Column("ticker", String, primary_key=True),
    Column("due", Float, nullable=False),
    Column("response", JSON, nullable=False),
    Column("final_price", Float),
    Column("outcome", String, nullable=False, default="pending"))

def _hybrid_table():
    _hybrid_log.create(engine, checkfirst=True)

def _saved_hybrid(ticker):
    _hybrid_table()
    with SessionLocal() as db:
        return db.execute(select(_hybrid_log.c.response).where(_hybrid_log.c.ticker == ticker)).scalar_one_or_none()

def _save_hybrid(response, due):
    with SessionLocal() as db:
        db.execute(_hybrid_log.insert().values(ticker=response["ticker"], due=due, response=response, outcome="pending"))
        db.commit()

_history_lock = asyncio.Lock()
_next_close_check = {}


async def _hybrid_inputs(reference):
    """Keep historical context but insist on a verified final hour from Coinbase."""
    async with httpx.AsyncClient(timeout=5.0) as client:
        fresh,source = await windows.minutes(client,reference,windows.HYBRID_BARS)
    coverage = windows.coverage(fresh,reference,source)
    if coverage["consecutive"] < windows.HYBRID_BARS:
        return [], coverage
    cached = await asyncio.to_thread(candles_mod.get_cached_candles,60,timedelta(days=1))
    older = [c for c in cached if c["time"] < fresh[0][0] and c["volume"]>0]
    return older + [dict(time=t,open=o,high=h,low=l,close=c,volume=v)
                    for t,o,h,l,c,v in fresh],coverage


async def _recheck_closes(now):
    # Never hold the issuance lock (or a DB transaction) during remote settlement.
    with SessionLocal() as db:
        pending = db.execute(select(_hybrid_log).where(
            _hybrid_log.c.outcome=="pending",_hybrid_log.c.due<=now-10,
            _hybrid_log.c.ticker.like("BTCUSD-FIXED15M-%")
        ).order_by(_hybrid_log.c.due.desc())).mappings().all()
    due = [r for r in pending if _next_close_check.get(r["ticker"],0)<=now][:4]
    if not due:
        return
    async with httpx.AsyncClient(timeout=5.0) as client:
        for row in due:
            key,end = row["ticker"],int(row["due"])
            _next_close_check[key] = now + windows.retry_delay(now-end)
            try:
                bars,_ = await windows.minutes(client,end,1)
            except windows.RETRY_ERRORS as exc:
                logging.warning("Coinbase close unavailable %s: %s",key,type(exc).__name__)
                continue
            if not bars:
                continue
            final = bars[-1][4]
            p = row["response"]
            hit = (final > p["reference_price"]) == (p["prediction"]["up"] >= 50)
            with SessionLocal() as db:
                db.execute(update(_hybrid_log).where(
                    _hybrid_log.c.ticker==key,_hybrid_log.c.outcome=="pending"
                ).values(final_price=final, outcome="correct" if hit else "incorrect"))
                db.commit()
            _next_close_check.pop(key,None)


@router.get("/hybrid-history")
async def hybrid_history():
    _hybrid_table()
    if not _history_lock.locked():
        async with _history_lock:
            await _recheck_closes(time.time())
    with SessionLocal() as db:
        records = [dict(r) for r in db.execute(
            select(_hybrid_log).order_by(_hybrid_log.c.due.desc())).mappings()]
    now = time.time()
    for row in records:
        # A display state only. A subsequently published exact close remains eligible.
        if row["outcome"]=="pending" and now>=row["due"]+windows.CLOSE_GRACE:
            row["outcome"]="no_close"
    counts = {k: sum(r["outcome"] == k for r in records)
              for k in ("correct","incorrect","pending","no_close")}
    return {"total": len(records), **counts, "history": records[:50]}


_hybrid_training_lock = asyncio.Lock()

def _flow_vector(p):
    import math
    values = [p["base_prediction"]["up"]/100 if "base_prediction" in p else p["prediction"]["up"]/100]
    for window in ("60", "300", "900"):
        flow = p.get("research_flow", {}).get(window) or {}
        values.extend(flow.get(k) for k in ("imbalance", "cvd", "volume", "trades"))
    formulas = p.get("research_formulas", {})
    values.extend(formulas.get(k) for k in ("microprice_offset", "dom_top_imbalance", "ofi_sampled", "hawkes_buy_kernel_5", "hawkes_sell_kernel_5", "hawkes_buy_kernel_30", "hawkes_sell_kernel_30", "hawkes_buy_kernel_60", "hawkes_sell_kernel_60"))
    return [float(v) if v is not None and math.isfinite(float(v)) else float("nan") for v in values]

def _train_flow_overlay():
    import numpy as np
    from sklearn.impute import SimpleImputer
    from sklearn.preprocessing import StandardScaler
    from sklearn.linear_model import LogisticRegression
    from sklearn.pipeline import make_pipeline
    from sklearn.metrics import brier_score_loss
    _hybrid_table()
    with SessionLocal() as db:
        rows = db.execute(select(_hybrid_log).where(_hybrid_log.c.outcome.in_(["correct","incorrect"])).order_by(_hybrid_log.c.due)).mappings().all()
    rows = [r for r in rows if r["response"].get("research_formulas") and r["response"].get("target")=="coinbase_direction_fixed_15m" and r["final_price"] is not None]
    if len(rows)<400:
        return None, {"status":"collecting", "samples":len(rows), "minimum":400}
    X = np.array([_flow_vector(r["response"]) for r in rows])
    y = np.array([int(r["final_price"]>r["response"]["reference_price"]) for r in rows])
    a,b=int(len(y)*.7),int(len(y)*.85)
    model=make_pipeline(SimpleImputer(strategy="median",add_indicator=True),StandardScaler(),LogisticRegression(C=.1,max_iter=2000))
    model.fit(X[:a-1],y[:a-1])
    scores={}
    for name, sl in (("validation",slice(a,b-1)),("test",slice(b,None))):
        scores[name+"_overlay"]=float(brier_score_loss(y[sl],model.predict_proba(X[sl])[:,1]))
        scores[name+"_base"]=float(brier_score_loss(y[sl],X[sl,0]))
    accepted=all(scores[k+"_overlay"]<min(scores[k+"_base"],.25) for k in ("validation","test"))
    return (model if accepted else None), {"status":"accepted" if accepted else "rejected","samples":len(rows),**scores}

async def prepare_hybrid():
    global _hybrid_model, _hybrid_trained_at, _flow_model, _flow_report
    if _hybrid_training_lock.locked():
        return
    if _hybrid_model is not None and time.time()-_hybrid_trained_at < 86400:
        return
    async with _hybrid_training_lock:
        try:
            from backend.btcmarket import hybrid_model
            cutoff = int(time.time() // 60)*60
            rows = candles_mod.get_cached_candles(60, timedelta(days=30))
            closed = sorted((c for c in rows if c["time"]+60<=cutoff and c["volume"]>0), key=lambda c:c["time"])
            if len(closed)<6500:
                return
            trained = await asyncio.to_thread(hybrid_model.train_model, closed)
            _hybrid_model = trained
            _hybrid_trained_at = time.time()
            _flow_model, _flow_report = await asyncio.to_thread(_train_flow_overlay)
            logging.info("BTC hybrid background training ready: %s candles", len(closed))
        except Exception:
            logging.exception("BTC hybrid background training failed")

@router.get("/hybrid")
async def get_hybrid():
    global _hybrid_model, _hybrid_trained_at

    async with _hybrid_lock:
        try:
            from backend.btcmarket import hybrid_model

            # Fixed UTC quarter-hour BTC direction; never revise a saved forecast.
            now = time.time()
            reference = int(now // 900) * 900
            ticker = f"BTCUSD-FIXED15M-{reference}"
            saved = _saved_hybrid(ticker)
            if saved is not None:
                return saved
            if now - reference >= 60:
                return {"status": "waiting_data"}

            if _hybrid_model is None:
                return {"status": "waiting_history", "reason": "background_training_not_ready"}

            models, weights, report = _hybrid_model

            try:
                closed, coverage = await _hybrid_inputs(reference)
            except windows.RETRY_ERRORS:
                return {"status":"waiting_data", "reason":"coinbase_unavailable"}
            if not closed or time.time()-reference >= 60:
                return {"status":"waiting_data","coverage":coverage}

            result = await asyncio.to_thread(
                hybrid_model.predict,
                models,
                weights,
                closed
            )

            if result is None:
                return {"status": "waiting_features"}

            generated_at = time.time()
            if generated_at >= reference + 60:
                return {"status": "waiting_data"}

            from backend.btcmarket.fast_stream import flow_at, formula_features
            research_flow = {str(s): flow_at(reference, s) for s in (60, 300, 900)}
            response = {
                "status": "ok",
                "ticker": ticker,
                "research_flow": research_flow,
                "research_formulas": formula_features(reference),
                "prediction": result,
                "validation": report,
                "reference_price": closed[-1]["close"],
                "generated_at": generated_at,
                "reference_time": reference,
                "due": closed[-1]["time"] + 960,
                "horizon_seconds": 900,
                "simulation": True,
                "target": "coinbase_direction_fixed_15m"
            }

            response["base_prediction"] = dict(result)
            response["flow_validation"] = _flow_report
            if _flow_model is not None:
                probability = float(_flow_model.predict_proba([_flow_vector(response)])[0,1])
                response["prediction"] = {**result, "up": round(probability*100,2), "down": round((1-probability)*100,2)}
            if time.time() >= reference+60:
                return {"status":"waiting_data"}
            try:
                _save_hybrid(response, response["due"])
            except IntegrityError:
                return _saved_hybrid(ticker) or {"status": "waiting_data"}
            return response

        except Exception:
            logging.exception("Hybrid model error")
            return {"status": "model_error"}
@router.get("/kalshi-data-check")
async def kalshi_data_check():
    from backend.btcmarket.hybrid_model import (
        fetch_kalshi_history
    )

    markets = await fetch_kalshi_history(20)

    return {
        "source": "kalshi",
        "contracts": len(markets),
        "yes": sum(
            m.get("result") == "yes"
            for m in markets
        ),
        "no": sum(
            m.get("result") == "no"
            for m in markets
        ),
        "simulation": True
    }
from sqlalchemy.exc import IntegrityError

_kalshi_training_task = None
_kalshi_training_state = {"status": "not_started"}
_kalshi_trained_model = None
_kalshi_retry_at = 0.0
_prediction_lock = asyncio.Lock()
_prediction_cache = None
_prediction_next = 0.0
_kalshi_history_lock = asyncio.Lock()

# Deliberately separate from Coinbase direction history. No orders or trades.
_kalshi_log = Table("btc_kalshi_predictions_v1", MetaData(),
    Column("ticker", String, primary_key=True),
    Column("due", Float, nullable=False),
    Column("response", JSON, nullable=False),
    Column("official_result", String),
    Column("outcome", String, nullable=False, default="pending"),
    Column("last_checked", Float, nullable=False, default=0.0))


def _kalshi_saved(ticker):
    _kalshi_log.create(engine, checkfirst=True)
    with SessionLocal() as db:
        return db.execute(select(_kalshi_log.c.response).where(
            _kalshi_log.c.ticker == ticker)).scalar_one_or_none()


def _kalshi_save(response, due):
    with SessionLocal() as db:
        try:
            db.execute(_kalshi_log.insert().values(ticker=response["ticker"],
                due=due, response=response, outcome="pending", last_checked=0.0))
            db.commit()
            return response
        except IntegrityError:
            db.rollback()
            # Another worker may have persisted this same contract.
            existing = db.execute(select(_kalshi_log.c.response).where(
                _kalshi_log.c.ticker == response["ticker"])).scalar_one_or_none()
            if existing is None:
                raise
            return existing


@router.get("/kalshi-prediction-history")
async def kalshi_prediction_history():
    from backend.btcmarket.hybrid_model import fetch_official_result
    import httpx

    async with _kalshi_history_lock:
        _kalshi_log.create(engine, checkfirst=True)
        now = time.time()
        with SessionLocal() as db:
            pending = db.execute(select(_kalshi_log).where(
                _kalshi_log.c.outcome == "pending",
                _kalshi_log.c.due <= now,
                _kalshi_log.c.last_checked < now - 60,
            ).order_by(_kalshi_log.c.last_checked, _kalshi_log.c.due).limit(10)).mappings().all()
        for row in pending:
            try:
                result = await fetch_official_result(row["ticker"])
            except httpx.HTTPError as exc:
                if isinstance(exc, httpx.HTTPStatusError) and exc.response.status_code == 429:
                    break
                result = None
            values = {"last_checked": time.time()}
            if result in ("yes", "no"):
                predicted_yes = row["response"]["prediction"]["up"] >= 50
                values.update(official_result=result,
                    outcome="correct" if predicted_yes == (result == "yes") else "incorrect")
            with SessionLocal() as db:
                db.execute(update(_kalshi_log).where(
                    _kalshi_log.c.ticker == row["ticker"],
                    _kalshi_log.c.outcome == "pending").values(**values))
                db.commit()
            await asyncio.sleep(0.3)
        with SessionLocal() as db:
            from sqlalchemy import func
            counts = dict(db.execute(select(_kalshi_log.c.outcome, func.count())
                .group_by(_kalshi_log.c.outcome)).all())
            records = db.execute(select(_kalshi_log).order_by(
                _kalshi_log.c.due.desc()).limit(50)).mappings().all()
        return {"source": "kalshi", "total": sum(counts.values()),
                **{k: counts.get(k, 0) for k in ("correct", "incorrect", "pending")},
                "history": [dict(r) for r in records], "simulation": True}


async def run_kalshi_training():
    global _kalshi_training_state, _kalshi_trained_model, _kalshi_retry_at
    from backend.btcmarket.hybrid_model import build_kalshi_dataset, train_kalshi_model
    try:
        _kalshi_training_state = {"status": "downloading", "simulation": True}
        dataset = await build_kalshi_dataset(400)
        _kalshi_training_state = {"status": "training", "contracts": len(dataset),
                                  "simulation": True}
        trained = await asyncio.to_thread(train_kalshi_model, dataset)
        _kalshi_trained_model = trained
        _kalshi_training_state = {"status": "ready", "source": "kalshi",
            "contracts": len(dataset), "validation": trained[2],
            "trained_at": time.time(), "simulation": True}
        _kalshi_retry_at = time.time() + 86400
    except Exception:
        logging.exception("Kalshi experimental training failed")
        _kalshi_training_state = {"status": "training_error", "simulation": True,
                                  "retry_after_seconds": 300}
        _kalshi_retry_at = time.time() + 300


@router.get("/kalshi-training")
async def kalshi_training():
    global _kalshi_training_task
    if ((_kalshi_training_task is None or _kalshi_training_task.done())
            and time.time() >= _kalshi_retry_at):
        _kalshi_training_task = asyncio.create_task(run_kalshi_training())
    return _kalshi_training_state


@router.get("/kalshi-prediction")
async def kalshi_prediction():
    global _prediction_cache, _prediction_next
    async with _prediction_lock:
        now = time.time()
        if _prediction_cache and _prediction_cache["expires"] > now:
            return _prediction_cache["response"]
        if now < _prediction_next:
            return {"status": "waiting_retry"}
        _prediction_next = now + 15
        result = await _compute_kalshi_prediction()
        if result.get("status") == "ok":
            expires = result["due"]
            if time.time() < expires:
                _prediction_cache = {"expires": expires, "response": result}
            else:
                return {"status": "waiting_market"}
        elif result.get("status") == "rate_limited":
            _prediction_next = time.time() + 60
        return result


async def _compute_kalshi_prediction():
    import httpx
    from backend.btcmarket.hybrid_model import (
        fetch_kalshi_candles, market_window, first_minute_features, predict_kalshi
    )
    try:
        market = await kalshi_poll.get_current_market()
        if not market or not market.get("ticker"):
            return {"status": "waiting_market"}
        window = market_window(market)
        if window is None:
            return {"status": "waiting_market"}
        start, end, strike = window
        now = time.time()
        if not start <= now < end:
            return {"status": "waiting_market"}
        saved = _kalshi_saved(market["ticker"])
        if saved is not None:
            return saved
        await kalshi_training()
        if _kalshi_trained_model is None:
            return _kalshi_training_state
        if now < start + 60:
            return {"status": "waiting_first_candle"}
        if now >= start + 120:
            return {"status": "waiting_next_contract"}
        candles = await fetch_kalshi_candles(market["ticker"], start, start + 60)
        features = first_minute_features(market, candles)
        if features is None:
            return {"status": "waiting_features"}
        models, weights, report = _kalshi_trained_model
        hybrid_prediction = await asyncio.to_thread(predict_kalshi, models, weights, features)
        method = report["selected_method"]
        midpoint = float(features["midpoint"])
        prediction = (hybrid_prediction if method == "hybrid" else
                      {"up": round(midpoint * 100, 2), "down": round((1-midpoint) * 100, 2)})
        generated_at = time.time()
        if prediction is None or generated_at >= start + 120:
            return {"status": "waiting_features"}
        response = {"status": "ok", "source": "kalshi", "ticker": market["ticker"],
            "prediction": prediction, "method": method, "hybrid_prediction": hybrid_prediction,
            "validation": report, "close_time": market["close_time"],
            "reference_price": strike, "reference_time": start + 60, "due": end,
            "generated_at": generated_at, "market_midpoint": features["midpoint"],
            "simulation": True, "experimental": True, "target": "official_kalshi_yes_no"}
        return _kalshi_save(response, end)
    except httpx.HTTPStatusError as exc:
        if exc.response.status_code == 429:
            return {"status": "rate_limited", "retry_after_seconds": 60}
        logging.exception("Kalshi market request failed")
        return {"status": "error"}
    except Exception:
        logging.exception("Kalshi experimental prediction failed")
        return {"status": "error"}


@router.get("/research-report")
async def research_report(version: str = "latest"):
    """Read an offline benchmark artifact only; never train or submit orders on request."""
    import json
    from pathlib import Path
    root = Path(__file__).resolve().parents[1] / "btcmarket/artifacts"
    if version in ("1","2","3","4"):
        path = root / f"research_report_v{version}.json"
    else:
        path = next((root / f"research_report_v{v}.json" for v in (4,3,2,1) if (root / f"research_report_v{v}.json").exists()),root / "research_report_v1.json")
    if not path.exists():
        return {"status": "pending", "simulation": True}
    try:
        report = json.loads(path.read_text(encoding="utf-8"))
        if report.get("status") != "research_only" or report.get("simulation") is not True:
            return {"status": "invalid_report", "simulation": True}
        return report
    except (OSError, ValueError):
        return {"status": "invalid_report", "simulation": True}


@router.get("/direction-report")
async def direction_report():
    import json
    from pathlib import Path
    path=Path(__file__).resolve().parents[1]/"btcmarket/artifacts/direction_report_v1.json"
    try:
        data=json.loads(path.read_text(encoding="utf-8"))
        if data.get("status")=="research_only" and data.get("simulation") is True:
            return data
    except (OSError,ValueError):
        pass
    return {"status":"pending","simulation":True}


@router.get("/direction-audit")
async def direction_audit():
    from backend.btcmarket.direction_audit import report
    return await asyncio.to_thread(report)


@router.get("/neural-report")
async def neural_report():
    """Offline neural comparison, never promotes a production model."""
    import json
    from pathlib import Path
    path = Path(__file__).resolve().parents[1] / "btcmarket/artifacts/neural_report_v1.json"
    try:
        report = json.loads(path.read_text(encoding="utf-8"))
        if report.get("status") == "research_only" and report.get("simulation") is True:
            return report
    except (OSError, ValueError):
        pass
    return {"status": "pending", "simulation": True}


@router.get("/live-feed")
async def live_feed():
    from backend.btcmarket.live_forecast import snapshot
    data = snapshot()
    market = data.get("market")
    if market:
        data["market"] = {**{k: market.get(k) for k in ("ticker","event_ticker","title","floor_strike","open_time","close_time","rules_primary")},
                          **{k: float(market.get(k+"_dollars",0) or 0) for k in ("yes_bid","yes_ask","no_bid","no_ask")},
                          "volume": float(market.get("volume_fp",0) or 0)}
    return data


@router.get("/live-stream")
async def live_stream():
    """Persistent one-way stream; bounded rate and no DB or external I/O per frame."""
    import json
    import asyncio
    from fastapi.responses import StreamingResponse

    async def generate():
        previous = None
        last_sent = 0
        while True:
            data = await live_feed()
            signature = json.dumps({k:v for k,v in data.items() if k != "server_at"}, separators=(",",":"))
            now = time.monotonic()
            if signature != previous or now-last_sent >= 1:
                yield "data: " + json.dumps(data,separators=(",",":")) + "\n\n"
                previous, last_sent = signature, now
            await asyncio.sleep(.1)

    return StreamingResponse(generate(), media_type="text/event-stream",
        headers={"Cache-Control":"no-cache, no-transform","X-Accel-Buffering":"no"})


@router.get("/forward-audit")
async def forward_audit():
    from backend.btcmarket.forecast_audit import report
    return await asyncio.to_thread(report)


_math_log = Table("btc_math_predictions", MetaData(),
    Column("ticker", String, primary_key=True),
    Column("response", JSON, nullable=False))

@router.get("/math-signal")
async def math_signal():
    from backend.btcmarket.fast_stream import flow_at, formula_features
    now = time.time()
    start = int(now//900)*900
    ticker = str(start)
    _math_log.create(engine, checkfirst=True)
    with SessionLocal() as db:
        saved = db.execute(select(_math_log.c.response).where(_math_log.c.ticker==ticker)).scalar_one_or_none()
        if saved is not None:
            return saved
    if now-start>=60:
        return {"status":"waiting_next_period","reference_time":start}
    f = formula_features(start)
    flow = flow_at(start,300) or {}
    buy,sell = f.get("hawkes_buy_kernel_30"),f.get("hawkes_sell_kernel_30")
    values = {"CVD":flow.get("cvd"),"Microprecio":f.get("microprice_offset"),"OFI":f.get("ofi_sampled"),"Hawkes":buy-sell if buy is not None and sell is not None else None}
    votes = {k: ("SUBE" if v>0 else "BAJA" if v<0 else "NEUTRAL") if v is not None else None for k,v in values.items()}
    up=sum(v=="SUBE" for v in votes.values())
    down=sum(v=="BAJA" for v in votes.values())
    if up+down<3:
        return {"status":"waiting_data","signals":votes,"reference_time":start}
    # Learn per-formula directional reliability exclusively from earlier settled periods.
    with SessionLocal() as db:
        past = db.execute(select(_math_log.c.response)).scalars().all()
    reliability = {}
    for name in votes:
        observations = [p for p in past if p.get("due",start+1)<start and p.get("actual") in ("SUBE","BAJA") and p.get("signals",{}).get(name) in ("SUBE","BAJA")]
        hits = sum(p["signals"][name]==p["actual"] for p in observations)
        n = len(observations)
        # Shrink to equal weights until enough prospective evidence exists.
        reliability[name] = {"samples":n,"hits":hits,"weight":max(0.0,2*(hits+20)/(n+40)-1) if n>=100 else 0.0}
    calibrated = all(reliability[k]["samples"]>=100 for k,v in votes.items() if v in ("SUBE","BAJA"))
    score = sum((1 if v=="SUBE" else -1 if v=="BAJA" else 0)*(reliability[k]["weight"] if calibrated else 1.0) for k,v in votes.items())
    response={"status":"ok","reference_time":start,"due":start+900,"signals":votes,"direction":"SUBE" if score>1e-9 else "BAJA" if score< -1e-9 else "NEUTRAL","calibration":reliability,"calibrated":calibrated,"up_votes":up,"down_votes":down,"experimental":True,"raw_features":values,"flow":flow,"formula_features":f}
    if time.time()>=start+60:
        return {"status":"waiting_next_period","reference_time":start}
    with SessionLocal() as db:
        try:
            db.execute(_math_log.insert().values(ticker=ticker,response=response))
            db.commit()
        except IntegrityError:
            db.rollback()
            return db.execute(select(_math_log.c.response).where(_math_log.c.ticker==ticker)).scalar_one()
    return response


@router.get("/math-history")
async def math_history():
    """Evaluate frozen signals against completed Coinbase candles, never retroactively predict."""
    _math_log.create(engine, checkfirst=True)
    rows = await asyncio.to_thread(candles_mod.get_cached_candles, 60, timedelta(days=30))
    now = time.time()
    prices = {r["time"]+60:r["close"] for r in rows if r["time"]+60<=now and r["volume"]>0}
    with SessionLocal() as db:
        records = db.execute(select(_math_log).order_by(_math_log.c.ticker.desc())).mappings().all()
        history = []
        counts = dict(correct=0,incorrect=0,neutral=0,pending=0)
        for row in records:
            p = dict(row["response"])
            outcome = p.get("outcome","pending")
            if outcome=="pending":
                a,b=prices.get(p["reference_time"]),prices.get(p["due"])
                if a is not None and b is not None:
                    actual="SUBE" if b>a else "BAJA"
                    outcome="neutral" if p["direction"]=="NEUTRAL" else "correct" if p["direction"]==actual else "incorrect"
                    p.update(outcome=outcome,reference_price=a,final_price=b,actual=actual)
                    db.execute(update(_math_log).where(_math_log.c.ticker==row["ticker"]).values(response=p))
            counts[outcome]+=1
            history.append(p)
        db.commit()
    return {"total":len(history),**counts,"history":history[:50]}
