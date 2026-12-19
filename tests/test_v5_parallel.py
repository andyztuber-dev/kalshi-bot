"""Prospective comparisons on isolated journals and Coinbase fixtures."""
import json
import tempfile
import unittest
from unittest.mock import patch, Mock, AsyncMock
from pathlib import Path

import numpy as np
from fastapi import Response

from backend.v5 import parallel as p, journal as j, worker, routes, STEP

T=1800000000


def primary(t,depth=None):
    a=dict(v5=.6,reference=100.,group="clear",tree_cat=.55,tree_light=.65,
           evidence={},regime=1,momentum=.1,fitted=t-60)
    if depth is not None:
        a["depth"]=depth
    return a


def baseline(t):
    return dict(reference_price=100.,ticker=f"BTCUSD-FIXED15M-{t}",
                target="coinbase_direction_fixed_15m",generated_at=t+3,status="ok",
                reference_time=t,due=t+STEP,horizon_seconds=STEP,prediction={"up":50})


class Comparison(unittest.TestCase):
    def setUp(self):
        d=tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.root=Path(d.name)
        self.db=j.init(self.root/"test.db",T)
        self.addCleanup(self.db.close)

    def summary(self,at):
        return p.summary(self.db,at,j.side,j.outcome)

    def test_independent_scores_before_and_after_hybrid(self):
        for i in range(2):
            t=T+i*STEP
            j.save(self.db,t,t+2,primary(t,.2 if i else None))
            if i:
                self.assertTrue(j.attach(self.db,t,baseline(t),t+4))
            self.assertTrue(p.save(self.db,t,t+5,t-60,100,(.3,.7),None))
            self.assertEqual(p.combine(self.db,t,t+5),bool(i))
            if not i:
                self.assertTrue(j.attach(self.db,t,baseline(t),t+8))
                self.assertTrue(p.combine(self.db,t,t+8))
            self.assertFalse(p.combine(self.db,t,t+14))
            self.assertFalse(p.save(self.db,t,t+20,t-60,100,(.99,.99),None))
            live=self.summary(t+25)["live"]
            self.assertEqual(live["directions"]["three"],"BAJA")
            self.assertEqual(live["directions"]["four"],"SUBE")
            self.assertEqual(live["directions"].get("five"),"BAJA" if i else None)
            self.assertEqual(self.summary(t+25)["stats"]["four"]["n"],i)
            j.settle(self.db,t,100 if i else 101,t+910)
        s=self.summary(T+1810)["stats"]
        self.assertEqual((s["four"]["n"],s["four"]["hits"],s["four"]["v5_hits"]),(2,1,1))
        self.assertEqual((s["five"]["n"],s["five"]["hits"],s["five"]["blend_hits"]),(1,1,0))
        self.assertEqual(j.summarize(self.db,T+1810)["blend"]["total"],2)
        reopened=j.init(self.root/"test.db",T+2000)
        self.addCleanup(reopened.close)
        self.assertEqual(p.summary(reopened,T+2000,j.side,j.outcome)["stats"],s)

    def test_missing_late_and_mismatched_inputs(self):
        def save(at=T+5,fit=T-60,ref=100,scores=(.5,.3)):
            return p.save(self.db,T,at,fit,ref,scores,None)
        self.assertFalse(save())
        j.save(self.db,T,T+2,primary(T))
        self.assertFalse(save(at=T+1))
        self.assertFalse(save(at=T+60))
        self.assertFalse(save(ref=99))
        self.assertFalse(save(fit=T+1))
        self.assertFalse(save(fit=T-172801))
        self.assertFalse(save(scores=(float("nan"),.3)))
        self.assertTrue(save())
        self.assertFalse(j.attach(self.db,T,baseline(T),T+60))
        self.assertFalse(p.combine(self.db,T,T+61))
        j.settle(self.db,T,102,T+910)
        s=self.summary(T+920)["stats"]
        self.assertEqual((s["xgb"]["n"],s["xgb"]["paired"],s["three"]["n"]),(1,0,0))
        self.assertEqual(j.summarize(self.db,T+920)["pairs"],1)

    def test_stale_and_expired_signals_hidden(self):
        j.save(self.db,T,T+2,primary(T))
        p.save(self.db,T,T+6,T-60,100,(.3,.7),.1)
        with patch.object(routes,"ROOT",self.root),patch.object(routes,"time") as clock:
            for updated,now,visible in [(10,11,True),(10,36,False),(899,900,False)]:
                snap=dict(updated=T+updated,trials=self.summary(T+updated))
                (self.root/"status.json").write_text(json.dumps(snap))
                clock.time.return_value=T+now
                self.assertEqual(bool(routes.status(Response())["trials"]["live"]),visible)

    def test_book_size_inverse_and_absence(self):
        self.assertIsNone(p.imbalance(None))
        a=np.tile(np.array([1,np.log1p(1),-1,np.log1p(3)],dtype="<f4"),(32,10))
        self.assertAlmostEqual(p.imbalance(a.tobytes()),.5,places=5)

    def test_closed_only_and_gap(self):
        rng=np.random.default_rng(4)
        starts=np.arange(T-30*86400,T,60)
        prices=42000+np.cumsum(rng.normal(0,10,len(starts)))
        rows=list(zip(starts,prices,prices+1,prices-1,prices,rng.uniform(.1,8,len(starts))))
        m=p.train(rows,T-900)
        a=m.predict(rows[-241:],T,prices[-1])
        self.assertEqual(a,m.predict(rows[-241:]+[(T,1,2,1,2,50)],T,prices[-1]))
        with self.assertRaises(ValueError):
            m.predict(rows[-241:-1],T,prices[-1])
        with self.assertRaises(ValueError):
            m.predict(rows[-241:],T,prices[-1]+1)


class Worker(unittest.IsolatedAsyncioTestCase):
    async def test_primary_saved_even_on_secondary_failure(self):
        for fail in (True,False):
            db=j.init(":memory:",T)
            self.addCleanup(db.close)
            e=worker.Experiment(db,None,None)
            e.models=Mock()
            e.models.predict.return_value=primary(T)
            e.trial=Mock(asof=T-60)
            e.trial.predict.side_effect=ValueError if fail else None
            e.trial.predict.return_value=(.55,.7)
            e.observe=AsyncMock(return_value=[(T-i*60,100,101,99,100,3) for i in range(300,0,-1)])
            with patch.object(worker,"time") as tm,patch.object(j,"read_candles",return_value=[]), \
                 patch.object(j,"read_base",return_value=baseline(T)),patch.object(worker.log,"exception"):
                tm.time.return_value=T+5
                await e.opening()
                tm.time.return_value=T+8
                await e.match()
                await e.match()
                s=e.snapshot()
                self.assertEqual(s["live"]["directions"]["v5"],"SUBE")
                self.assertEqual(s["blend"]["total"],1)
                self.assertEqual(bool(s["trials"]["live"]),not fail)
                if not fail:
                    self.assertEqual(s["trials"]["live"]["directions"]["four"],"SUBE")
