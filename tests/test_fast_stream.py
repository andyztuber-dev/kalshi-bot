import unittest
from unittest.mock import patch
from datetime import datetime, timezone
from backend.btcmarket import fast_stream as stream
from backend.btcmarket import live_forecast as live

class FastStreamTests(unittest.TestCase):
    def setUp(self):
        self.now=1800000000
        self.iso=lambda t:datetime.fromtimestamp(t,timezone.utc).isoformat()
        stream.spot=stream.quote=None
    def tearDown(self):
        stream.spot=stream.quote=None
    def test_spot_ordering_and_age(self):
        msg={"type":"ticker","product_id":"BTC-USD","price":"47000","time":self.iso(self.now)}
        self.assertTrue(stream.accept_spot(msg,self.now))
        self.assertFalse(stream.accept_spot({**msg,"time":self.iso(self.now-1)},self.now))
        self.assertFalse(stream.accept_spot({**msg,"product_id":"ETH-USD"},self.now))
        self.assertFalse(stream.accept_spot({**msg,"price":"NaN"},self.now))
        self.assertFalse(stream.accept_spot({**msg,"time":self.iso(self.now-20)},self.now))
    def test_quote_ticker_age_and_complement(self):
        msg={"type":"ticker","msg":{"market_ticker":"A","yes_bid_dollars":".4","yes_ask_dollars":".45","ts_ms":self.now*1000}}
        self.assertFalse(stream.accept_quote(msg,"B",self.now))
        self.assertTrue(stream.accept_quote(msg,"A",self.now))
        self.assertEqual(stream.quote["no_ask_dollars"],.6)
        self.assertFalse(stream.accept_quote(msg,"A",self.now+20))
    def test_stream_used_only_for_current_ticker(self):
        market={"ticker":"A","open_time":self.iso(self.now-200),"close_time":self.iso(self.now+700)}
        stream.spot={"price":47000,"event_at":self.now-.1,"received_at":self.now}
        stream.quote={"ticker":"B","event_at":self.now,"received_at":self.now,"yes_bid_dollars":.2}
        with patch.object(live.kalshi_poll,"cached_market",return_value=(market,self.now)),patch.object(live.candles,"get_latest_tick",return_value=None):
            m, info=live.live_inputs(self.now)
            self.assertEqual(info["spot_source"],"websocket")
            self.assertEqual(info["market_source"],"rest")
            self.assertNotIn("yes_bid_dollars",m)
            stream.quote["ticker"]="A"
            m,info=live.live_inputs(self.now)
            self.assertEqual(info["market_source"],"websocket")
            self.assertEqual(m["yes_bid_dollars"],.2)
