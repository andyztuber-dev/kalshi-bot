import unittest,json
from backend.v5 import journal,v6,hour_selector as h

class TestHourSelector(unittest.TestCase):
    def setUp(self):
        self.t=1800000000; self.db=journal.init(":memory:",self.t);h.init(self.db)
    def test_shrink_and_same_cohort(self):
        totals={"n":100,"models":{"v6":{"n":100,"hits":50},"tcn":{"n":100,"hits":60},"xgb":{"n":9,"hits":9}}}
        hours={"03":{"n":4,"models":{"v6":{"n":4,"hits":4},"tcn":{"n":4,"hits":3},"xgb":{"n":4,"hits":4}}}}
        key,e=h.select({"v6":.4,"tcn":.6,"xgb":.7},{"total":totals,"hours":hours},"03")
        self.assertEqual(key,"tcn")
        self.assertNotIn("xgb",e["ranks"])
        self.assertEqual(e["mode"],"hour_shrunk")
    def test_fixed_fallback_and_settlement(self):
        t=self.t
        v6.save(self.db,t,t+25,100,dict(score=.4,price_score=.4,features={},mode="price_attention"))
        self.assertFalse(h.open_call(self.db,t+34))
        self.assertTrue(h.open_call(self.db,t+35))
        self.assertFalse(h.open_call(self.db,t+36))
        self.assertEqual(h.summary(self.db,t+40)["live"]["model"],"v6")
        self.db.execute("UPDATE v6_calls SET final=99,checked=?",(t+920,))
        self.assertEqual(h.summary(self.db,t+910)["stats"]["n"],0)
        s=h.summary(self.db,t+921)
        self.assertEqual(s["stats"]["hits"],1)
        self.assertEqual(s["baseline_v6"]["hits"],1)
    def test_no_backfill(self):
        self.assertFalse(h.open_call(self.db,self.t+60))
        self.assertFalse(h.open_call(self.db,self.t+35))
        self.assertEqual(h.summary(self.db,self.t+1000)["stats"]["n"],0)
if __name__=="__main__":unittest.main()
