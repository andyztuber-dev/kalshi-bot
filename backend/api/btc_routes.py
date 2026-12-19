"""API routes for the KXBTC15M market data module: candles, live market, and orderbook history."""
from datetime import timedelta

from fastapi import APIRouter

from backend.btcmarket import candles as candles_mod
from backend.btcmarket import kalshi_poll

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

@router.get("/hybrid-history")
async def hybrid_history():
    async with _hybrid_lock:
        _hybrid_table()
        rows = await candles_mod.get_candles("1m", "1d")
        now = time.time()
        prices = {c["time"] + 60: c["close"] for c in rows if c["time"] + 60 <= now and c["volume"] > 0}
        with SessionLocal() as db:
            pending = db.execute(select(_hybrid_log).where(_hybrid_log.c.outcome == "pending")).mappings().all()
            for row in pending:
                final = prices.get(row["due"])
                if final is None:
                    continue
                p = row["response"]
                actual_up = final > p["reference_price"]
                predicted_up = p["prediction"]["up"] >= 50
                outcome = "correct" if actual_up == predicted_up else "incorrect"
                db.execute(update(_hybrid_log).where(_hybrid_log.c.ticker == row["ticker"]).values(final_price=final, outcome=outcome))
            db.commit()
            records = db.execute(select(_hybrid_log).order_by(_hybrid_log.c.due.desc())).mappings().all()
        counts = {k: sum(r["outcome"] == k for r in records) for k in ("correct", "incorrect", "pending")}
        return {"total": len(records), **counts, "history": [dict(r) for r in records[:50]]}



@router.get("/hybrid")
async def get_hybrid():
    global _hybrid_model, _hybrid_trained_at

    async with _hybrid_lock:
        try:
            from backend.btcmarket import hybrid_model

            market = await kalshi_poll.get_current_market()

            if not market or not market.get("ticker"):
                return {"status": "waiting_market"}

            ticker = market["ticker"]
            now = time.time()

            saved = _saved_hybrid(ticker)
            if saved is not None:
                return saved

            if (
                _hybrid_model is None
                or now - _hybrid_trained_at > 86400
            ):
                rows = await candles_mod.get_candles(
                    "1m", "1w"
                )

                closed = [
                    c for c in rows
                    if c["time"] + 60 <= now
                    and c["volume"] > 0
                ]

                if len(closed) < 1200:
                    return {
                        "status": "waiting_history",
                        "candles": len(closed)
                    }

                _hybrid_model = await asyncio.to_thread(
                    hybrid_model.train_model, closed
                )

                _hybrid_trained_at = time.time()

            models, weights, report = _hybrid_model

            rows = await candles_mod.get_candles(
                "1m", "1d"
            )

            now = time.time()

            closed = [
                c for c in rows
                if c["time"] + 60 <= now
                and c["volume"] > 0
            ]

            if (
                len(closed) < 60
                or now - closed[-1]["time"] > 180
            ):
                return {"status": "waiting_data"}

            result = await asyncio.to_thread(
                hybrid_model.predict,
                models,
                weights,
                closed
            )

            if result is None:
                return {"status": "waiting_features"}

            response = {
                "status": "ok",
                "ticker": ticker,
                "prediction": result,
                "validation": report,
                "reference_price": closed[-1]["close"],
                "generated_at": now,
                "reference_time": closed[-1]["time"] + 60,
                "due": closed[-1]["time"] + 960,
                "horizon_seconds": 900,
                "simulation": True,
                "target": "coinbase_direction"
            }

            _save_hybrid(response, response["due"])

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
import asyncio

_kalshi_training_task = None
_kalshi_training_state = {"status": "not_started"}
_kalshi_trained_model = None


async def run_kalshi_training():
    global _kalshi_training_state
    global _kalshi_trained_model

    from backend.btcmarket.hybrid_model import (
        build_kalshi_dataset,
        train_kalshi_model
    )

    try:
        _kalshi_training_state = {
            "status": "downloading"
        }

        dataset = await build_kalshi_dataset(200)

        _kalshi_training_state = {
            "status": "training",
            "contracts": len(dataset)
        }

        _kalshi_trained_model = await asyncio.to_thread(
            train_kalshi_model, dataset
        )

        models, weights, report = _kalshi_trained_model

        _kalshi_training_state = {
            "status": "ready",
            "source": "kalshi",
            "contracts": len(dataset),
            "validation": report,
            "simulation": True
        }

    except Exception as exc:
        _kalshi_training_state = {
            "status": "error",
            "message": str(exc)
        }


@router.get("/kalshi-training")
async def kalshi_training():
    global _kalshi_training_task

    if _kalshi_training_task is None:
        _kalshi_training_task = asyncio.create_task(
            run_kalshi_training()
        )

    return _kalshi_training_state
_prediction_lock = asyncio.Lock()
_prediction_cache = None
_prediction_next = 0.0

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
            from datetime import datetime
            expires = datetime.fromisoformat(result["close_time"].replace("Z", "+00:00")).timestamp()
            if time.time() < expires:
                _prediction_cache = {"expires": expires, "response": result}
            else:
                return {"status": "waiting_market"}
        elif result.get("status") == "error" and "429" in result.get("message", ""):
            _prediction_next = time.time() + 60
            return {"status": "rate_limited", "retry_after_seconds": 60}
        return result

async def _compute_kalshi_prediction():
    from datetime import datetime
    import time
    import httpx
    import pandas as pd
    from backend.btcmarket.hybrid_model import (
        KALSHI_API,
        fetch_kalshi_candles,
        kalshi_features
    )

    if _kalshi_trained_model is None:
        await kalshi_training()
        return _kalshi_training_state

    try:
        market = await kalshi_poll.get_current_market()
        markets = [market] if market else []

        now = time.time()

        for market in markets:
            start = datetime.fromisoformat(
                market["open_time"].replace("Z", "+00:00")
            ).timestamp()

            end = datetime.fromisoformat(
                market["close_time"].replace("Z", "+00:00")
            ).timestamp()

            if not start <= now < end:
                continue

            if end - start != 900:
                continue

            if now < start + 60:
                return {"status": "waiting_first_candle"}

            candles = await fetch_kalshi_candles(
                market["ticker"], start, start + 60
            )

            for candle in candles:
                if candle.get("end_period_ts") != start + 60:
                    continue

                features = kalshi_features(candle)

                if features is None:
                    continue

                models, weights, report = _kalshi_trained_model

                X = pd.DataFrame([features])

                p = float(sum(
                    w * m.predict_proba(X)[0, 1]
                    for w, m in zip(weights, models)
                ))

                return {
                    "status": "ok",
                    "source": "kalshi",
                    "ticker": market["ticker"],
                    "prediction": {
                        "up": round(p * 100, 2),
                        "down": round((1-p) * 100, 2)
                    },
                    "validation": report,
                    "close_time": market["close_time"],
                    "reference_price": market.get("floor_strike"),
                    "generated_at": time.time(),
                    "simulation": True,
                    "experimental": True
                }

            return {"status": "waiting_features"}

        return {"status": "waiting_market"}

    except Exception as exc:
        return {
            "status": "error",
            "message": str(exc)
        }
