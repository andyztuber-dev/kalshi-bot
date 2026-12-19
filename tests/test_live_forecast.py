import unittest
from datetime import datetime, timezone
from unittest.mock import patch
from backend.btcmarket import live_forecast as live

class LiveForecastTests(unittest.TestCase):
    def setUp(self):
        self.now = 1800000000
        iso = lambda t: datetime.fromtimestamp(t, timezone.utc).isoformat()
        self.market = {"ticker":"A","floor_strike":100,"open_time":iso(self.now-300),
                       "close_time":iso(self.now+600),"yes_bid_dollars":"0.44","yes_ask_dollars":"0.46"}
        self.info = {"spot":101,"market_fresh":True,"spot_fresh":True,"close":self.now+600}
        self.history = [{"time":self.now-60*i,"close":100+i*.01+(.2 if i%2 else 0)}
                        for i in range(60,0,-1)]

    def test_probability_recomputed_during_contract(self):
        above = live.estimate(self.market,self.info,self.history,self.now)
        below = live.estimate(self.market,{**self.info,"spot":99},self.history,self.now)
        self.assertGreater(above["gbm_yes"],.5)
        self.assertLess(below["gbm_yes"],.5)
        self.assertAlmostEqual(above["market_yes"],.45)
        self.assertEqual(above["seconds_remaining"],600)
        self.assertIsNone(live.estimate(self.market,{**self.info,"spot_fresh":False},self.history,self.now))
        self.assertIsNone(live.estimate(self.market,self.info,self.history[:-3],self.now))

    def test_actual_exchange_time_and_contract_rollover(self):
        tick = (datetime.fromtimestamp(self.now,timezone.utc).replace(tzinfo=None),101)
        with patch.object(live.kalshi_poll,"cached_market",return_value=(self.market,self.now)), \
             patch.object(live.candles,"get_latest_tick",return_value=tick), \
             patch.object(live.candles,"get_latest_trade_timestamp",return_value=self.now-25):
            _, info = live.live_inputs(self.now)
            self.assertFalse(info["spot_fresh"])
            self.assertTrue(info["market_fresh"])
        with patch.object(live.kalshi_poll,"cached_market",return_value=(self.market,self.now+601)), \
             patch.object(live.candles,"get_latest_tick",return_value=tick), \
             patch.object(live.candles,"get_latest_trade_timestamp",return_value=self.now):
            self.assertFalse(live.live_inputs(self.now+601)[1]["market_fresh"])

    def test_cached_forecast_expired_or_wrong_market(self):
        info = {**self.info,"spot_trade_at":self.now,"market_observed_at":self.now}
        with patch.object(live,"live_inputs",return_value=(self.market,info)), patch.object(live.time,"time",return_value=self.now):
            with patch.object(live,"_forecast",{"ticker":"B","generated_at":self.now}):
                self.assertIsNone(live.snapshot()["forecast"])
            with patch.object(live,"_forecast",{"ticker":"A","generated_at":self.now-16}):
                self.assertIsNone(live.snapshot()["forecast"])
            with patch.object(live,"_forecast",{"ticker":"A","generated_at":self.now-5}):
                self.assertIsNotNone(live.snapshot()["forecast"])
