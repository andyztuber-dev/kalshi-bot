import unittest
from unittest.mock import patch
from backend.api import btc_routes as routes
from backend.btcmarket import hybrid_model


class FixedDirectionTests(unittest.IsolatedAsyncioTestCase):
    async def test_fresh_full_horizon_and_next_quarter(self):
        t=1800000000
        cache={}
        def bars(end):
            return [(s,99,101,98,100,1) for s in range(end-3600,end,60)],"advanced"
        with patch.object(routes.time,"time",return_value=t+3) as clock, \
             patch.object(routes,"_hybrid_model",(None,None,{})), \
             patch.object(routes,"_saved_hybrid",side_effect=cache.get), \
             patch.object(routes,"_save_hybrid",side_effect=lambda response,due:cache.update({response["ticker"]:response})), \
             patch.object(routes.windows,"minutes",return_value=bars(t)) as candles, \
             patch.object(routes.candles_mod,"get_cached_candles",return_value=[]), \
             patch.object(hybrid_model,"predict",return_value={"up":55,"down":45}) as predict:
            a=await routes.get_hybrid()
            self.assertEqual(a["reference_time"],t)
            self.assertEqual(a["due"],t+900)
            for offset in (4,65,899):
                clock.return_value=t+offset
                self.assertEqual(a,await routes.get_hybrid())
            self.assertEqual(predict.call_count,1)
            clock.return_value=t+904
            self.assertEqual((await routes.get_hybrid())["status"],"waiting_data")
            candles.return_value=bars(t+900)
            b=await routes.get_hybrid()
            self.assertEqual(b["due"],t+1800)
            self.assertNotEqual(a["ticker"],b["ticker"])
            clock.return_value=t+1860
            self.assertEqual((await routes.get_hybrid())["status"],"waiting_data")
            self.assertEqual(len(cache),2)
