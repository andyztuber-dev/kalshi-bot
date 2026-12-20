"""Bounded, public, read-only Kalshi market discovery with official host failover."""
import asyncio
import logging
import math
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime

import httpx

logger = logging.getLogger("trading_bot")
HOSTS = ("https://external-api.kalshi.com/trade-api/v2",
         "https://api.elections.kalshi.com/trade-api/v2")
POLL_SECONDS = 5
MAX_FAILURE_DELAY = 15


def confirmed_target(market, now, series="KXBTC15M"):
    """Only a genuine 15-minute contract covering now, never a prior strike."""
    if not isinstance(market, dict):
        return None
    try:
        ticker = market["ticker"]
        opened = datetime.fromisoformat(market["open_time"].replace("Z", "+00:00"))
        closed = datetime.fromisoformat(market["close_time"].replace("Z", "+00:00"))
        if opened.tzinfo is None or closed.tzinfo is None:
            return None
        start, end = opened.timestamp(), closed.timestamp()
        strike = float(market["floor_strike"])
        if (not isinstance(ticker,str) or not ticker.startswith(series+"-")
                or not start <= now < end or end-start != 900
                or not math.isfinite(strike) or strike <= 0):
            return None
        return dict(ticker=ticker, floor_strike=strike, open_time=market["open_time"],
                    close_time=market["close_time"])
    except (KeyError, ValueError, TypeError, AttributeError, OverflowError):
        return None


def retry_after(value, now):
    # Honor upstream rate limits. Never switch hosts to evade a 429.
    try:
        delay = float(value)
    except (TypeError, ValueError):
        try:
            delay = parsedate_to_datetime(value).timestamp()-now
        except (TypeError, ValueError, AttributeError, OverflowError):
            delay = 30
    return max(2, delay) if math.isfinite(delay) else 30


class MarketRateLimit(Exception):
    def __init__(self, delay):
        self.delay = delay


class MarketReader:
    def __init__(self):
        self.preferred = HOSTS[0]

    async def fetch(self, series, now, client=None):
        if client is None:
            async with httpx.AsyncClient(timeout=httpx.Timeout(3.,connect=2.),
                                         follow_redirects=False) as session:
                return await self.fetch(series, now, session)
        last_error = None
        for host in (self.preferred, *(h for h in HOSTS if h != self.preferred)):
            try:
                response = await asyncio.wait_for(client.get(host+"/markets",
                    params={"series_ticker":series,"status":"open","limit":100}),timeout=3.5)
                if response.status_code == 429:
                    raise MarketRateLimit(retry_after(response.headers.get("Retry-After"),now))
                # Only service/network failures warrant failing over.
                response.raise_for_status()
                data = response.json()
                if not isinstance(data.get("markets"),list):
                    raise ValueError("invalid market list")
                if host != self.preferred:
                    logger.info("Kalshi market-data failover recovered on %s",host)
                self.preferred = host
                return data["markets"]
            except MarketRateLimit:
                raise
            except httpx.HTTPStatusError as exc:
                if exc.response.status_code < 500:
                    raise
                last_error = exc
            except (httpx.TransportError, asyncio.TimeoutError, ValueError, AttributeError) as exc:
                last_error = exc
        raise last_error or RuntimeError("Kalshi hosts unavailable")
