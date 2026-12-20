"""Read-only continuous BTC analytics. No order submission or paper-trade creation."""
import asyncio
import math
import time
from datetime import datetime, timedelta, timezone

from backend.btcmarket import candles, kalshi_poll, fast_stream, market_context
from backend.btcmarket.model import gbm_yes_probability, realized_volatility_per_second

MAX_SPOT_AGE = 12
MAX_MARKET_AGE = 15
MAX_FORECAST_AGE = 15
_forecast = None
_ml = None
_bias = None
_bias_at = 0
_ml_next = 0
_history = []
_history_at = 0


def fresh(timestamp, now, limit):
    return timestamp is not None and -2 <= now - timestamp <= limit


def live_inputs(now=None):
    now = time.time() if now is None else now
    market, observed = kalshi_poll.cached_market()
    tick = candles.get_latest_tick()
    trade_time = candles.get_latest_trade_timestamp()
    received = tick[0].replace(tzinfo=timezone.utc).timestamp() if tick else None
    spot_ok = bool(tick and fresh(trade_time, now, MAX_SPOT_AGE)
                   and fresh(received, now, MAX_SPOT_AGE))
    spot_source = "rest"
    spot_value = tick[1] if spot_ok else None
    stream_spot = fast_stream.spot
    if stream_spot and fresh(stream_spot["event_at"], now, MAX_SPOT_AGE) and fresh(stream_spot["received_at"], now, MAX_SPOT_AGE) and (not spot_ok or stream_spot["event_at"] >= trade_time):
        spot_value, trade_time, received = stream_spot["price"], stream_spot["event_at"], stream_spot["received_at"]
        spot_ok, spot_source = True, "websocket"
    market_ok = bool(market and fresh(observed, now, MAX_MARKET_AGE))
    market_source = "rest"
    quote_event = None
    q = fast_stream.quote
    if market and q and q["ticker"] == market["ticker"] and fresh(q["event_at"], now, MAX_MARKET_AGE) and fresh(q["received_at"], now, MAX_MARKET_AGE):
        market = {**market, **{k:v for k,v in q.items() if k.endswith("_dollars")}}
        observed, quote_event = q["received_at"], q["event_at"]
        market_ok, market_source = True, "websocket"
    try:
        close = datetime.fromisoformat(market["close_time"].replace("Z", "+00:00")).timestamp()
        opened = datetime.fromisoformat(market["open_time"].replace("Z", "+00:00")).timestamp()
        market_ok = market_ok and opened <= now < close
    except (TypeError, KeyError, ValueError, AttributeError):
        close = opened = None
        market_ok = False
    return market, {"spot": spot_value if spot_ok else None, "spot_trade_at": trade_time,
                    "spot_received_at": received, "spot_source": spot_source, "market_source": market_source, "market_event_at": quote_event,
                    "market_observed_at": observed, "spot_fresh": spot_ok,
                    "market_fresh": market_ok, "close": close, "opened": opened}


def reference_average_probability(ctx, strike, close, now, sigma):
    """Experimental arithmetic-Brownian approximation of the official 60s mean.
    No estimate in the final minute unless the official partial accumulator is fresh.
    Volatility is still estimated from Coinbase; not a calibrated BRTI model.
    """
    brti=ctx.get("brti")
    if not brti or not 0<strike or close<=now or not sigma>0:
        return None
    price=brti["price"]
    remaining=close-now
    if remaining>60:
        mean=price
        std=price*sigma*math.sqrt(remaining-60+60/3)
    else:
        one=ctx.get("brti_1hz")
        partial=one.get("final_minute") if one else None
        if not partial or abs(partial["window_start"]-(close-60))>2:
            return None
        n=partial["count"]
        if not 0<n<60 or abs(n-(60-remaining))>3:
            return None
        r=60-n
        mean=(partial["average"]*n+price*r)/60
        std=price*sigma*math.sqrt(r*(r+1)*(2*r+1)/6)/60
    if not math.isfinite(std) or std<=0:
        return None
    return min(.99,max(.01,.5*(1+math.erf((mean-strike)/(std*math.sqrt(2))))))


def volatility_regime(history):
    short=realized_volatility_per_second(history,lookback_minutes=30)
    long=realized_volatility_per_second(history,lookback_minutes=180)
    if not short or not long:
        return None
    ratio=short/long
    return {"ratio":ratio,"label":"high" if ratio>1.5 else "low" if ratio<.67 else "normal"}


def estimate(market, info, history, now):
    if not info["spot_fresh"] or not info["market_fresh"]:
        return None
    # Use only completed, contiguous real candle intervals. No artificial fallback volatility.
    completed = [c for c in history if c["time"]+60 <= now]
    if not completed or now-completed[-1]["time"] > 125:
        return None
    contiguous = [completed[-1]]
    for c in reversed(completed[:-1]):
        if contiguous[-1]["time"]-c["time"] != 60:
            break
        contiguous.append(c)
    contiguous.reverse()
    sigma = realized_volatility_per_second(contiguous)
    strike = float(market.get("floor_strike") or 0)
    bid, ask = (float(market.get(k) or 0) for k in ("yes_bid_dollars", "yes_ask_dollars"))
    if not sigma or not math.isfinite(sigma) or strike <= 0 or not 0 <= bid <= ask <= 1 or ask <= 0:
        return None
    p = gbm_yes_probability(info["spot"], strike, info["close"]-now, sigma)
    context=market_context.context(market["ticker"],now,info["spot"])
    brti_prob=reference_average_probability(context,strike,info["close"],now,sigma)
    return {"ticker": market["ticker"], "generated_at": now, "close": info["close"],
            "brti_yes":brti_prob,"regime":volatility_regime(contiguous),
            "gbm_yes": p, "market_yes": (bid+ask)/2, "spot": info["spot"],
            "strike": strike, "seconds_remaining": info["close"]-now,
            "simulation": True, "experimental": True}


async def refresh_forecast():
    global _forecast, _history, _history_at
    now = time.time()
    market, info = live_inputs(now)
    if not info["market_fresh"] or not info["spot_fresh"]:
        _forecast = None
        return
    if not _history or now-_history_at >= 15:
        _history = await asyncio.to_thread(candles.get_cached_candles, 60, timedelta(minutes=185))
        _history_at = time.time()
    now = time.time()
    market, info = live_inputs(now)
    _forecast = estimate(market, info, _history, now)


async def refresh_learned():
    """Independent inference using existing trained model, without executing its trade routine."""
    global _ml, _bias, _bias_at, _ml_next
    now = time.time()
    if now < _ml_next:
        return
    _ml_next = now + 15
    market, info = live_inputs(now)
    if not info["market_fresh"] or not info["spot_fresh"]:
        _ml = None
        return
    from backend.core import btc_paper_trading as paper
    from backend.core.btc_model_training import FEATURE_COLUMNS, get_live_settlement_bias, apply_calibration, apply_live_recalibration
    import numpy as np
    if not _forecast or _forecast["ticker"] != market["ticker"] or not fresh(_forecast["generated_at"], now, MAX_FORECAST_AGE):
        _ml = None
        return
    model = paper._load_model()
    if model is None:
        _ml = None
        return
    if _bias is None or now-_bias_at > 300:
        _bias = await asyncio.wait_for(get_live_settlement_bias(), timeout=8)
        _bias_at = time.time()
    if _bias is None:
        _ml = None
        return
    ctx = await paper._build_live_features(refresh_candles=False, settlement_bias_override=_bias, fetch_live_book=False)
    if not ctx or ctx["ticker"] != market["ticker"]:
        _ml = None
        return
    X = np.array([[ctx["features"][c] for c in FEATURE_COLUMNS]])
    if not np.isfinite(X).all():
        _ml = None
        return
    prob = await asyncio.to_thread(lambda: float(model.predict_proba(X)[0,1]))
    prob = apply_live_recalibration(apply_calibration(prob))
    end = time.time()
    current, fresh_info = live_inputs(end)
    if not fresh_info["spot_fresh"] or not fresh_info["market_fresh"] or current["ticker"] != ctx["ticker"] or end-now > 15 or not math.isfinite(prob) or not 0 <= prob <= 1:
        _ml = None
        return
    _ml = {"ticker": ctx["ticker"], "yes": prob, "generated_at": now}


def disagreement(forecast, learned):
    """Descriptive dispersion, not a calibrated confidence or trading instruction."""
    if not forecast:
        return {"status":"unavailable","models":0}
    probs={"gbm":forecast.get("gbm_yes"),"brti":forecast.get("brti_yes"),
           "xgboost":learned.get("yes") if learned else None}
    probs={k:p for k,p in probs.items() if isinstance(p,(int,float)) and math.isfinite(p) and 0<=p<=1}
    if len(probs)<2:
        return {"status":"insufficient_models","models":len(probs)}
    low,high=min(probs.values()),max(probs.values())
    status="disagreement" if low<.5<=high or high-low>=.20 else "agreement"
    return {"status":status,"models":len(probs),"min_yes":low,"max_yes":high,"spread":high-low,
            "market_yes":forecast.get("market_yes"),"experimental":True}


def snapshot():
    now = time.time()
    market, info = live_inputs(now)
    valid = info["market_fresh"] and info["spot_fresh"]
    forecast = _forecast if valid and _forecast and _forecast["ticker"] == market["ticker"] and fresh(_forecast["generated_at"], now, MAX_FORECAST_AGE) else None
    learned = _ml if valid and _ml and _ml["ticker"] == market["ticker"] and fresh(_ml["generated_at"], now, 25) else None
    context=market_context.context(market.get("ticker") if market else None,now,info["spot"])
    return {"server_at": now, **info, "context":context, "market": market if info["market_fresh"] else None,
            "kalshi_target": kalshi_poll.cached_display_target(now),
            "forecast": forecast, "learned": learned,"agreement":disagreement(forecast,learned), "simulation": True}
