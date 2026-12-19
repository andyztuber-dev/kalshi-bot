import json
import unittest
from unittest.mock import patch
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from backend.btcmarket import market_context as c, live_forecast as live, forecast_audit as audit
from backend.btcmarket.neural_research import encode_levels,make_sequence
from backend.btcmarket.research_dataset import causal_kalman

class ContextTests(unittest.TestCase):
    def tearDown(self):
        c.index_tick=c.index_fast=c.kraken=c.book=None
    def test_brti_and_partial_probability(self):
        now=1800000030
        data={"type":"cfbenchmarks_value","msg":{"index_id":"BRTI","data":json.dumps({"id":"BRTI","value":"100","time":now*1000}),"last_60s_windowed_average_15min":{"value":"102","window_size":30,"window_start_ts_ms":(now-30)*1000}}}
        self.assertTrue(c.accept_index(data,now))
        ctx=c.context("X",now,100)
        self.assertGreater(live.reference_average_probability(ctx,100,now+30,now,.0001),.5)
        self.assertIsNone(live.reference_average_probability({"brti":ctx["brti"],"brti_1hz":None},100,now+30,now,.0001))
        self.assertFalse(c.accept_index({"type":"cfbenchmarks_value","msg":{**data["msg"],"index_id":"ETHUSD_RTI"}},now))
    def test_book_gap_invalidates(self):
        b=c.Book("X")
        self.assertTrue(b.accept({"type":"orderbook_snapshot","sid":1,"seq":2,"msg":{"market_ticker":"X","yes_dollars_fp":[[".4","10"]],"no_dollars_fp":[[".5","5"]]}},100))
        self.assertAlmostEqual(b.context(100)["imbalance"],1/3)
        self.assertFalse(b.accept({"type":"orderbook_delta","sid":1,"seq":4,"msg":{"market_ticker":"X","side":"yes","price_dollars":".4","delta_fp":"1"}},101))
        self.assertIsNone(b.context(101))
    def test_depth_sequence_and_causal_kalman(self):
        x=encode_levels([[.4+i*.01,10] for i in range(10)],[[.45+i*.01,15] for i in range(10)])
        snapshots=[(100+i*5,x) for i in range(12)]
        self.assertEqual(make_sequence(snapshots,155).shape,(12,40))
        self.assertIsNone(make_sequence(snapshots[:-1]+[(156,x)],155))
        self.assertEqual(causal_kalman([100,101,999],[0,60,120])[:2],causal_kalman([100,101,20],[0,60,120])[:2])
    def test_audit_immutable_and_official(self):
        now=1800000000
        d={"market":{"ticker":"X","floor_strike":100},"market_fresh":True,"spot_fresh":True,"opened":now-65,"close":now+835,"spot":101,
           "forecast":{"ticker":"X","generated_at":now-1,"gbm_yes":.6,"market_yes":.5},"learned":None}
        row=audit.build_row(d,now)
        self.assertEqual(row["minute"],1)
        self.assertIsNone(audit.build_row(d,now+836))
        e=create_engine("sqlite://")
        with patch.object(audit,"engine",e),patch.object(audit,"SessionLocal",sessionmaker(bind=e)),patch.object(audit,"_initialized",False),patch.object(audit.time,"time",return_value=now+1000):
            audit.persist(row);audit.persist({**row,"payload":{"probabilities":{"gbm":.1}}})
            audit.reconcile("X",None)
            self.assertEqual(audit.report()["settled"],0)
            audit.reconcile("X","yes")
            report=audit.report()
            self.assertEqual(report["settled"],1)
            self.assertEqual(next(x for x in report["metrics"] if x["model"]=="gbm")["accuracy"],1)
