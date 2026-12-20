import json,sqlite3,time,unittest,asyncio
from unittest.mock import patch
import numpy as np
from backend.v5 import v6,journal,v6_transformer

class V6Tests(unittest.TestCase):
    def setUp(self):
        self.t=1800000000
        self.db=journal.init(":memory:",self.t)
    def test_fixed_not_overwrite_late(self):
        t=self.t;data=dict(score=.51,price_score=.51,features={},mode="price_attention")
        self.assertFalse(v6.save(self.db,t,t+60,100,data))
        self.assertTrue(v6.save(self.db,t,t+25,100,data))
        self.assertFalse(v6.save(self.db,t,t+30,100,{**data,"score":.2}))
        self.assertEqual(self.db.execute("SELECT count(*) FROM calls").fetchone()[0],0)
        self.assertEqual(json.loads(self.db.execute("SELECT data FROM v6_calls").fetchone()[0])["score"],.51)
    def test_future_data_not_used(self):
        t=self.t;prices={t-i*900:100+i for i in range(17)}
        x=v6.tokens(prices,t)
        prices[t+900]=100000
        np.testing.assert_equal(x,v6.tokens(prices,t))
        del prices[t-900];self.assertIsNone(v6.tokens(prices,t))
    def test_book_temporal_guard(self):
        t=self.t
        book=np.array([q for i in range(10) for q in (101+i,2,99-i,3)],float)
        rows=[(t-60+i*4,t-59+i*4,book) for i in range(15)]
        a=v6.book_features(rows,t)
        self.assertTrue(a)
        self.assertEqual(a,v6.book_features(rows+[(t,t+1,book*10)],t))
        self.assertAlmostEqual(a["depth_imbalance"],.2)
        self.assertEqual(v6.book_features(rows[:5],t),{})
    def test_no_unvalidated_candidate(self):
        self.assertEqual(v6.micro_score({"validation":{"passed":False}},.55,{}),.55)
    def test_model_bounds(self):
        model=json.loads(v6.SEED.read_text())
        x=v6.tokens({self.t-i*900:100+i for i in range(17)},self.t)
        self.assertTrue(0<v6.score(model,x)<1)
        self.assertTrue(0<v6_transformer.predict(model["transformer"],x)<1)
    def test_open_independent_of_v5(self):
        t=self.t; candles=[(t-i*60,100,101,99,100,1) for i in range(241,0,-1)]
        exp=v6.Experiment(self.db,None,[])
        with patch.object(v6.time,"time",return_value=t+27),patch.object(journal,"read_base",return_value=None):
            asyncio.run(exp.open((t,candles,100)))
        out=exp.summary(t+30)
        self.assertIsNotNone(out["live"])
        self.assertIsNotNone(out["live"]["transformer_score"])
        self.assertEqual(self.db.execute("SELECT count(*) FROM calls").fetchone()[0],0)
    def test_regime_challenger_only_and_temporal(self):
        t=self.t; candles=[(t-i*60,100,101,99,100,1) for i in range(241,0,-1)]
        exp=v6.Experiment(self.db,None,[])
        challenger=exp.seed["regime_candidate"]
        prices={t-i*900:100 for i in range(17)}
        original=v6.tokens(prices,t)
        prices[t+900]=500
        np.testing.assert_equal(v6.regime_design(original),v6.regime_design(v6.tokens(prices,t)))
        with patch.object(v6.time,"time",return_value=t+27),patch.object(journal,"read_base",return_value=None):
            asyncio.run(exp.open((t,candles,100)))
        live=exp.summary(t+30)["live"]
        self.assertEqual(live["score"],live["price_score"])
        self.assertTrue(0<live["regime_score"]<1)
        self.assertEqual(exp.summary(t+30)["regime_research"]["candidate"]["n"],0)
        self.db.execute("UPDATE v6_calls SET final=101,checked=?",(t+920,))
        paired=exp.summary(t+921)["regime_research"]
        self.assertEqual(paired["candidate"]["n"],1)
        self.assertEqual(paired["v6"]["n"],1)
    def test_summary_uses_only_resolved(self):
        t=self.t
        v6.save(self.db,t,t+25,100,dict(score=.51,price_score=.51,features={},mode="price_attention"))
        exp=v6.Experiment(self.db,None,[])
        self.db.execute("UPDATE v6_calls SET final=101,checked=?",(t+920,))
        self.assertEqual(exp.summary(t+910)["stats"]["n"],0)
        self.assertEqual(exp.summary(t+921)["stats"]["hits"],1)
if __name__=="__main__":unittest.main()
