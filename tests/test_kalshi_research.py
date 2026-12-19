"""Offline tests; no orders, API calls, or credentials."""
import unittest
from datetime import datetime, timezone
import numpy as np
import pandas as pd
from backend.btcmarket.research_dataset import research_rows, attach_point_in_time
from backend.btcmarket.research_model import split_contracts, evaluate_minute, net_cost_test
from backend.btcmarket.research_dataset import FEATURES

def iso(ts):
    return datetime.fromtimestamp(ts, timezone.utc).isoformat()

def fixture(i):
    start=i*900
    market={"ticker":str(i), "open_time":iso(start),"close_time":iso(start+900),
            "floor_strike":45000+i,"result":"yes" if i%2 else "no","settlement_ts":iso(start+910)}
    candles=[{"end_period_ts":start+n*60,"yes_bid":{"close_dollars":str(.3+.01*(i%10)+n*.001)},
              "yes_ask":{"close_dollars":str(.32+.01*(i%10)+n*.001)},
              "price":{"close_dollars":str(.31+.01*(i%10)+n*.001)},
              "volume_fp":str(25+n), "open_interest_fp":str(80+n)} for n in range(1,16)]
    return market,candles

class ResearchTests(unittest.TestCase):
    def test_no_future_leakage_at_all_cutoffs(self):
        market,candles=fixture(1)
        original=research_rows(market,candles)
        changed=research_rows(market,candles[:10]+[dict(c,volume_fp="9999999") for c in candles[10:]])
        self.assertEqual(original,changed)
        for row in original:
            self.assertEqual(row,research_rows(market,candles[:row["minute"]])[-1])
        self.assertEqual([r["minute"] for r in original],[1,5,10])

    def test_depth_strict_asof_and_btc_closed(self):
        market,candles=fixture(1)
        rows=pd.DataFrame(research_rows(market,candles))
        t=rows.timestamp.iloc[0]
        depth=pd.DataFrame([dict(ticker="1",timestamp=t-2,book_imbalance=.1,yes_bid_depth_log=2.,no_bid_depth_log=3.),
                            dict(ticker="1",timestamp=t+1,book_imbalance=.99,yes_bid_depth_log=99.,no_bid_depth_log=99.)])
        btc=pd.DataFrame({"closed_at":np.arange(t-20*60,t+1,60), "close":np.arange(45000.,45021.)})
        result=attach_point_in_time(rows,depth,btc)
        self.assertEqual(result.iloc[0]["book_imbalance"],.1)
        self.assertLessEqual(result.iloc[0]["closed_at"],t)
        self.assertTrue(pd.isna(result.iloc[1]["book_imbalance"]))

    def test_tournament_and_disjoint_contracts(self):
        rows=pd.DataFrame([r for i in range(180) for r in research_rows(*fixture(i))])
        train,val,test=split_contracts(rows)
        self.assertFalse(train&val or train&test or val&test)
        result=evaluate_minute(rows,1,(train,val,test),FEATURES)
        self.assertEqual(result["status"],"evaluated")
        self.assertEqual(len(result["test_metrics"]),6)
        self.assertEqual(result["selected_on_validation"],min(result["validation_metrics"],key=lambda k:result["validation_metrics"][k]["brier"]))

    def test_simulation_deducts_fees_and_stress(self):
        rows=pd.DataFrame({"yes_ask":[.5,.5],"no_ask":[.5,.5],"target":[1,0]})
        base=net_cost_test(rows,[.8,.8])
        stress=net_cost_test(rows,[.8,.8],.02)
        self.assertLess(base["net_pnl"],0)
        self.assertLess(stress["net_pnl"],base["net_pnl"])

if __name__=="__main__":
    unittest.main()
