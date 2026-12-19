import unittest
import numpy as np
import pandas as pd
from backend.btcmarket.direction_research import partitions, metric
from backend.btcmarket.direction_audit import summarize

class TestDirectionEvidence(unittest.TestCase):
    def test_split_horizon(self):
        data=pd.DataFrame({"target":[0,1]*1000},index=np.arange(0,120000,60))
        parts=partitions(data)
        for left,right in zip(parts,parts[1:]):
            self.assertLess(left.index.max()+900,right.index.min())
    def test_neutral_is_not_direction_call(self):
        m=metric([0,1],[.5,.5])
        self.assertIsNone(m["accuracy"])
        self.assertEqual(m["brier"],.25)
    def test_full_horizon_and_grid(self):
        def row(t,delay,final):
            return {"ticker":f"BTCUSD-15M-{t}","due":t+900,
                    "response":{"reference_time":t,"generated_at":t+delay,"reference_price":100,
                                "prediction":{"up":60}},
                    "outcome":"correct" if final else "pending","final_price":final}
        r=summarize([row(900,10,101),row(960,10,101),row(1800,61,101),row(2700,5,None)])
        self.assertEqual(r["records"],3)
        self.assertEqual(r["nonoverlapping"]["samples"],1)
        self.assertEqual(r["rolling"]["samples"],2)
        self.assertEqual(r["pending"],1)
        self.assertAlmostEqual(r["nonoverlapping"]["brier"],.16)
