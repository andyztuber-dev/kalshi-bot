import unittest
from unittest.mock import patch
from backend.btcmarket import live_forecast as live,forecast_audit as audit,market_context as ctx,orderbook
from backend.btcmarket.neural_research import candle_sequences
from backend.btcmarket.research_dataset import FEATURES
import pandas as pd

class EvidenceTests(unittest.TestCase):
    def test_disagreement_is_not_confidence(self):
        self.assertEqual(live.disagreement(None,None)["status"],"unavailable")
        self.assertEqual(live.disagreement({"gbm_yes":.6},None)["status"],"insufficient_models")
        self.assertEqual(live.disagreement({"gbm_yes":.6,"brti_yes":.4},None)["status"],"disagreement")
        self.assertEqual(live.disagreement({"gbm_yes":.65,"market_yes":.2},{"yes":.7})["models"],2)

    def test_audit_fee_and_matched_market(self):
        row={"result":"yes","minute":10,"payload":{"probabilities":{"gbm":.8,"market":.4},"yes_ask":.8,"no_ask":.6}}
        stats=audit.summarize([row,{"result":None,**{k:v for k,v in row.items() if k!="result"}}])
        model=next(x for x in stats if x["model"]=="gbm")
        self.assertEqual(model["samples"],1)
        self.assertEqual(model["market_accuracy_matched"],0)
        self.assertAlmostEqual(model["simulation"]["net_pnl"],.18)
        self.assertLess(model["simulation"]["stress_roi"],model["simulation"]["net_roi"])
        self.assertLess(model["accuracy_interval_95"][0],.5)
        self.assertAlmostEqual(model["calibration"][0]["observed_yes"],1)

    def test_rest_orderbook_fresh_ticker_only(self):
        with patch.object(orderbook,"_last_public_depth",{"ticker":"T","received_at":100,"imbalance":.3,"source":"rest"}):
            self.assertEqual(ctx.context("T",101)["book"]["source"],"rest")
            self.assertIsNone(ctx.context("OTHER",101)["book"])
            self.assertIsNone(ctx.context("T",116)["book"])

    def test_sequence_does_not_use_later_minute(self):
        rows=pd.DataFrame([{"ticker":"A","minute":n,**{k:n for k in FEATURES}} for n in [1,5,10]])
        _,x=candle_sequences(rows,5)
        self.assertEqual(x.shape,(1,2,len(FEATURES)))
        self.assertEqual(x.max(),5)
