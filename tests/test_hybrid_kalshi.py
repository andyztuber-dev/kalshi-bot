"""Offline regression tests; no API credentials, network, or order placement."""
import unittest
from unittest.mock import AsyncMock, patch
import httpx
from datetime import datetime, timezone
import numpy as np
import pandas as pd
from backend.btcmarket.hybrid_model import (
    KALSHI_FEATURES, first_minute_features, chronological_partitions,
    train_kalshi_model, predict_kalshi, build_kalshi_dataset,
)

def iso(ts):
    return datetime.fromtimestamp(ts, timezone.utc).isoformat()

class HybridTests(unittest.TestCase):
    def setUp(self):
        self.market = {"open_time": iso(900), "close_time": iso(1800), "floor_strike": 99000}
        self.candle = {"end_period_ts": 960, "yes_bid": {"close_dollars": ".44"},
                       "yes_ask": {"close_dollars": ".46"}, "price": {"close_dollars": ".45"},
                       "volume_fp": "10", "open_interest_fp": "23"}

    def test_exact_first_minute_and_no_complement(self):
        features = first_minute_features(self.market, [dict(self.candle, end_period_ts=1800), self.candle])
        self.assertEqual(tuple(features), KALSHI_FEATURES)
        self.assertAlmostEqual(features["no_bid"], .54)
        self.assertAlmostEqual(features["no_ask"], .56)
        self.assertIsNone(first_minute_features(self.market, [dict(self.candle, end_period_ts=1800)]))
        self.assertIsNone(first_minute_features(self.market, [dict(self.candle, volume_fp="-1")]))
        self.assertIsNone(first_minute_features(dict(self.market, floor_strike=None), [self.candle]))

    def dataset(self):
        rows = []
        for i in range(200):
            m = dict(self.market, open_time=iso(i*900), close_time=iso((i+1)*900))
            c = dict(self.candle, end_period_ts=i*900+60, volume_fp=str(10+i%9))
            rows.append(dict(first_minute_features(m, [c]), ticker=str(i), timestamp=i*900+60,
                             close_ts=(i+1)*900, settled_at=(i+1)*900+120, target=i%2))
        return pd.DataFrame(rows)

    def test_chronological_purge_and_duplicate(self):
        df=self.dataset()
        df=pd.concat([df, df.iloc[[0]]]).sample(frac=1, random_state=42)
        train,val,test=chronological_partitions(df)
        self.assertLess(train.settled_at.max(), val.timestamp.min())
        self.assertLess(val.settled_at.max(), test.timestamp.min())
        self.assertEqual(len(set(train.ticker)&set(test.ticker)),0)
        self.assertEqual(len(test),30)

    def test_three_models_and_baseline(self):
        df=self.dataset()
        models,weights,report=train_kalshi_model(df)
        self.assertEqual(len(models),3)
        self.assertAlmostEqual(sum(weights),1)
        self.assertEqual(report["samples"],30)
        self.assertIn("market_baseline_brier",report)
        prediction=predict_kalshi(models,weights,df.iloc[-1].to_dict())
        self.assertAlmostEqual(prediction["up"]+prediction["down"],100)
        self.assertIsNone(predict_kalshi(models,weights,{}))
        self.assertTrue(np.isfinite(report["log_loss"]))

class BatchHistoryTests(unittest.IsolatedAsyncioTestCase):
    async def test_batch_is_keyed_by_ticker_and_ignores_late_candles(self):
        market = {"ticker":"T1", "open_time":iso(900), "close_time":iso(1800),
                  "floor_strike":99000, "result":"yes", "settlement_ts":iso(1810)}
        candle = {"end_period_ts":960, "yes_bid":{"close_dollars":".4"},
                  "yes_ask":{"close_dollars":".5"}, "price":{"close_dollars":".45"},
                  "volume_fp":"2", "open_interest_fp":"10"}
        fake = httpx.Response(200, json={"markets":[
            {"market_ticker":"OTHER","candlesticks":[candle]},
            {"market_ticker":"T1","candlesticks":[dict(candle,end_period_ts=1800),candle]}
        ]}, request=httpx.Request("GET","https://external-api.kalshi.com"))
        with patch("backend.btcmarket.hybrid_model.fetch_kalshi_history", AsyncMock(return_value=[market])), \
             patch("httpx.AsyncClient.get", AsyncMock(return_value=fake)) as get, \
             patch("backend.btcmarket.hybrid_model.asyncio.sleep", AsyncMock()):
            data = await build_kalshi_dataset(1)
        self.assertEqual(len(data),1)
        self.assertEqual(data.iloc[0]["ticker"],"T1")
        self.assertEqual(data.iloc[0]["target"],1)
        self.assertEqual(data.iloc[0]["timestamp"],960)
        self.assertEqual(get.call_args.kwargs["params"]["market_tickers"],"T1")

if __name__ == "__main__":
    unittest.main()
