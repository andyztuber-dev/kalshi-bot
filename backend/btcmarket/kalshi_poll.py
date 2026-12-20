"""
Live Kalshi KXBTC15M market poller.

Kalshi's REST API has no historical-orderbook endpoint, so "past day"/"past
month" history for the yes/no implied-probability chart does not exist upstream
-- it only exists for as long as we've been recording it ourselves. This module
polls the current window's top-of-book every KXBTC_POLL_INTERVAL_SECONDS and
persists a snapshot, building that history up over time.
"""
import logging
import asyncio
import time
from datetime import datetime, timedelta, timezone
from typing import Optional, List

from backend.config import settings
from backend.models.database import SessionLocal, KxBtcSnapshot, KxBtcCandle, BtcCandle
from backend.btcmarket import kalshi_market_data as md

logger = logging.getLogger("trading_bot")

_reader = md.MarketReader()
_last_prune: Optional[datetime] = None


def _parse_kalshi_time(raw: Optional[str]) -> Optional[datetime]:
    if not raw:
        return None
    return datetime.fromisoformat(raw.replace("Z", "+00:00")).replace(tzinfo=None)


_market_lock = asyncio.Lock()
_market_cache = None
_market_next = 0.0
_market_observed_at = None
_display_target = None
_failures = 0
_restored = False

def cached_market():
    """Actual fresh market observations for analytics; never the display cache."""
    return _market_cache, _market_observed_at


def cached_display_target(now=None):
    """Immutable strike-only snapshot, valid only during its actual contract."""
    now = time.time() if now is None else now
    if not _display_target or not md.confirmed_target(_display_target, now, settings.KXBTC15M_SERIES_TICKER):
        return None
    if not 0 <= now-_display_target["confirmed_at"] <= 900:
        return None
    return dict(_display_target)


def _restore_target():
    """Restore the current strike after a service restart from real recorded data."""
    db = SessionLocal()
    try:
        row = db.query(KxBtcSnapshot).order_by(KxBtcSnapshot.timestamp.desc()).first()
        if not row or not row.open_time or not row.close_time or not row.timestamp:
            return None
        def iso(t): return t.replace(tzinfo=timezone.utc).isoformat()
        now=time.time()
        target=md.confirmed_target(dict(ticker=row.ticker,floor_strike=row.floor_strike,
            open_time=iso(row.open_time),close_time=iso(row.close_time)),now,settings.KXBTC15M_SERIES_TICKER)
        observed=row.timestamp.replace(tzinfo=timezone.utc).timestamp()
        if target and 0 <= now-observed <= 900:
            return dict(target,confirmed_at=observed)
    finally:
        db.close()


async def get_current_market() -> Optional[dict]:
    """Short bounded read; preserve only the fixed strike for display on failure."""
    global _market_cache, _market_next, _market_observed_at, _display_target, _failures, _restored
    async with _market_lock:
        if not _restored:
            _restored=True
            try:
                _display_target=await asyncio.to_thread(_restore_target)
            except Exception:
                logger.warning("Kalshi display target restore unavailable")
        if time.monotonic() >= _market_next:
            try:
                markets=await _reader.fetch(settings.KXBTC15M_SERIES_TICKER,time.time())
                now=time.time()
                valid=[(m,md.confirmed_target(m,now,settings.KXBTC15M_SERIES_TICKER))
                       for m in markets]
                valid=[(m,t) for m,t in valid if t is not None]
                # Ambiguity must not introduce an incorrect contract price.
                if len(valid)==1:
                    market,target=valid[0]
                    _market_cache={**market,"floor_strike":target["floor_strike"]}
                    _market_observed_at=now
                    _display_target=dict(target,confirmed_at=now)
                    until=datetime.fromisoformat(target["close_time"].replace("Z","+00:00")).timestamp()-now
                    _market_next=time.monotonic()+min(md.POLL_SECONDS,max(.2,until))
                    if _failures:logger.info("Kalshi market-data connection recovered")
                    _failures=0
                else:
                    _market_cache=None
                    _market_observed_at=None
                    _market_next=time.monotonic()+2
            except Exception as exc:
                # Do NOT reuse stale market quotes in forecast or snapshot recording.
                _market_cache=None
                _market_observed_at=None
                _failures+=1
                wait=exc.delay if isinstance(exc,md.MarketRateLimit) else min(md.MAX_FAILURE_DELAY,2**min(_failures,4))
                _market_next=time.monotonic()+wait
                logger.warning("Kalshi market-data unavailable (%s); retry in %.1fs",type(exc).__name__,wait)
        now=time.time()
        if _market_cache and _market_observed_at is not None and 0<=now-_market_observed_at<=15:
            if md.confirmed_target(_market_cache,now,settings.KXBTC15M_SERIES_TICKER):
                return _market_cache
        return None


def _latest_btc_price() -> Optional[float]:
    db = SessionLocal()
    try:
        row = (
            db.query(BtcCandle)
            .filter(BtcCandle.granularity_seconds == 60)
            .order_by(BtcCandle.open_time.desc())
            .first()
        )
        return row.close if row else None
    finally:
        db.close()


def _prune_old_snapshots():
    global _last_prune
    now = datetime.utcnow()
    if _last_prune and (now - _last_prune) < timedelta(hours=1):
        return
    _last_prune = now
    cutoff = now - timedelta(days=settings.KXBTC_SNAPSHOT_RETENTION_DAYS)
    db = SessionLocal()
    try:
        deleted = db.query(KxBtcSnapshot).filter(KxBtcSnapshot.timestamp < cutoff).delete()
        db.commit()
        if deleted:
            logger.info(f"KXBTC15M snapshots: pruned {deleted} rows older than {settings.KXBTC_SNAPSHOT_RETENTION_DAYS}d")
    finally:
        db.close()


async def poll_and_record() -> Optional[dict]:
    """Fetch the current KXBTC15M market and persist a snapshot. Returns the snapshot dict, or None."""
    market = await get_current_market()
    if not market:
        return None

    snapshot = {
        "ticker": market.get("ticker", ""),
        "event_ticker": market.get("event_ticker", ""),
        "timestamp": datetime.utcnow(),
        "floor_strike": market.get("floor_strike"),
        "open_time": _parse_kalshi_time(market.get("open_time")),
        "close_time": _parse_kalshi_time(market.get("close_time")),
        "yes_bid": float(market.get("yes_bid_dollars", 0) or 0),
        "yes_ask": float(market.get("yes_ask_dollars", 0) or 0),
        "no_bid": float(market.get("no_bid_dollars", 0) or 0),
        "no_ask": float(market.get("no_ask_dollars", 0) or 0),
        "btc_price": _latest_btc_price(),
    }

    yes_mid = (snapshot["yes_bid"] + snapshot["yes_ask"]) / 2
    bucket = snapshot["timestamp"].replace(second=0, microsecond=0)

    db = SessionLocal()
    try:
        db.add(KxBtcSnapshot(**snapshot))

        row = db.query(KxBtcCandle).filter(KxBtcCandle.open_time == bucket).first()
        if row:
            row.high = max(row.high, yes_mid)
            row.low = min(row.low, yes_mid)
            row.close = yes_mid
        else:
            db.add(KxBtcCandle(open_time=bucket, open=yes_mid, high=yes_mid, low=yes_mid, close=yes_mid, volume=0.0))

        db.commit()
    finally:
        db.close()

    _prune_old_snapshots()
    return snapshot


def get_recent_snapshots(lookback: timedelta) -> List[dict]:
    db = SessionLocal()
    try:
        since = datetime.utcnow() - lookback
        rows = (
            db.query(KxBtcSnapshot)
            .filter(KxBtcSnapshot.timestamp >= since)
            .order_by(KxBtcSnapshot.timestamp.asc())
            .all()
        )
        return [
            {
                "time": int(r.timestamp.replace(tzinfo=timezone.utc).timestamp()),
                "ticker": r.ticker,
                "event_ticker": r.event_ticker,
                "floor_strike": r.floor_strike,
                "yes_bid": r.yes_bid,
                "yes_ask": r.yes_ask,
                "no_bid": r.no_bid,
                "no_ask": r.no_ask,
                "yes_mid": (r.yes_bid + r.yes_ask) / 2 if r.yes_bid is not None and r.yes_ask is not None else None,
                "btc_price": r.btc_price,
            }
            for r in rows
        ]
    finally:
        db.close()
