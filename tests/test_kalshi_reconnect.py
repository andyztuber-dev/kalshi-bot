import unittest
from datetime import datetime, timezone
from unittest.mock import AsyncMock, patch

import httpx
from backend.btcmarket import kalshi_market_data as md

T=1800000000
def market(t=T, ticker="KXBTC15M-TEST"):
    iso=lambda x: datetime.fromtimestamp(x,timezone.utc).isoformat()
    return dict(ticker=ticker,open_time=iso(t),close_time=iso(t+900),floor_strike=46000)


class MarketDataTests(unittest.IsolatedAsyncioTestCase):
    def test_target_only_for_exact_window(self):
        m=market()
        self.assertEqual(md.confirmed_target(m,T+899)["floor_strike"],46000)
        self.assertIsNone(md.confirmed_target(m,T+900))
        self.assertIsNone(md.confirmed_target(m,T-1))
        self.assertIsNone(md.confirmed_target(market(ticker="OTHER"),T+1))
        self.assertIsNone(md.confirmed_target({**m,"floor_strike":float("nan")},T+1))

    async def test_failover_and_healthy_host_preference(self):
        seen=[]
        def handle(req):
            seen.append(req.url.host)
            self.assertEqual(req.method,"GET")
            self.assertNotIn("KALSHI-ACCESS-KEY",req.headers)
            if req.url.host=="external-api.kalshi.com":
                raise httpx.ConnectTimeout("unreachable",request=req)
            return httpx.Response(200,json={"markets":[market()]})
        reader=md.MarketReader()
        async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as c:
            self.assertEqual(await reader.fetch("KXBTC15M",T,c),[market()])
            self.assertEqual(await reader.fetch("KXBTC15M",T,c),[market()])
        self.assertEqual(seen,["external-api.kalshi.com","api.elections.kalshi.com","api.elections.kalshi.com"])

    async def test_rate_limit_not_bypassed(self):
        seen=[]
        def handle(req):
            seen.append(req.url.host)
            return httpx.Response(429,headers={"Retry-After":"45"})
        async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as c:
            with self.assertRaises(md.MarketRateLimit) as err:
                await md.MarketReader().fetch("KXBTC15M",T,c)
        self.assertEqual(err.exception.delay,45)
        self.assertEqual(len(seen),1)

    async def test_both_fail(self):
        def handle(req):return httpx.Response(503)
        async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as c:
            with self.assertRaises(httpx.HTTPStatusError):
                await md.MarketReader().fetch("KXBTC15M",T,c)


class RecoveryTests(unittest.IsolatedAsyncioTestCase):
    async def test_fresh_reconnect_cache_is_display_only(self):
        from backend.btcmarket import kalshi_poll as poll
        with patch.object(poll,"_restored",True),patch.object(poll,"_market_next",0.),\
             patch.object(poll,"_market_cache",None),patch.object(poll,"_market_observed_at",None),\
             patch.object(poll,"_display_target",None),patch.object(poll,"_failures",0),\
             patch.object(poll.time,"time",return_value=T+2),\
             patch.object(poll._reader,"fetch",new=AsyncMock(return_value=[market()])):
            self.assertIsNotNone(await poll.get_current_market())
            poll._market_next=0
            poll._reader.fetch.side_effect=httpx.ConnectTimeout("unreachable")
            self.assertIsNone(await poll.get_current_market())
            self.assertEqual(poll.cached_market(),(None,None))
            self.assertEqual(poll.cached_display_target(T+100)["floor_strike"],46000)
            self.assertIsNone(poll.cached_display_target(T+900))
            poll._market_next=0
            poll._reader.fetch.side_effect=None
            self.assertIsNotNone(await poll.get_current_market())
            self.assertEqual(poll._failures,0)
