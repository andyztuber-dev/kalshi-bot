import unittest
from unittest.mock import AsyncMock, patch
from backend.api import btc_routes as routes
from backend.btcmarket import hybrid_model

class RollingDirectionTests(unittest.IsolatedAsyncioTestCase):
    async def test_fresh_full_horizon_and_next_minute(self):
        now=6005
        rows=[{"time": t, "volume": 1, "close":100} for t in range(2400,6000,60)]
        cache={}
        with patch.object(routes.time,"time",return_value=now) as clock, \
             patch.object(routes,"_hybrid_model",(None,None,{})), \
             patch.object(routes,"_hybrid_trained_at",6000), \
             patch.object(routes,"_saved_hybrid",side_effect=cache.get), \
             patch.object(routes,"_save_hybrid",side_effect=lambda response,due:cache.update({response["ticker"]:response})), \
             patch.object(routes.candles_mod,"get_candles",new_callable=AsyncMock,return_value=rows) as candles, \
             patch.object(hybrid_model,"predict",return_value={"up":55,"down":45}):
            a=await routes.get_hybrid()
            self.assertEqual(a["reference_time"],6000)
            self.assertEqual(a["due"],6900)
            self.assertEqual(a,await routes.get_hybrid())
            clock.return_value=6065
            self.assertEqual((await routes.get_hybrid())["status"],"waiting_data")
            candles.return_value=rows+[{"time":6000,"volume":1,"close":101}]
            b=await routes.get_hybrid()
            self.assertEqual(b["due"],6960)
            self.assertNotEqual(a["ticker"],b["ticker"])
