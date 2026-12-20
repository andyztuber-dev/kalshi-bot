import json
import unittest
from unittest.mock import patch,AsyncMock
import numpy as np
from backend.v5 import adaptive as a, sequence as q, journal as j, worker
from backend.v5.routes import status
from fastapi import Response
from pathlib import Path
import tempfile

T=1800000000


def data(p=.6):
    return dict(v5=p,reference=100.,group="clear",tree_cat=p,tree_light=p,
                evidence={},regime=1,momentum=.1,fitted=T-60)


class Adaptive(unittest.TestCase):
    def setUp(self):
        self.db=j.init(":memory:",T)
        self.addCleanup(self.db.close)
    def add(self,t,score=.6):
        x=data(score);x["fitted"]=t-60
        self.assertTrue(j.save(self.db,t,t+2,x))
    def test_freeze_and_scores(self):
        self.add(T)
        self.assertTrue(a.save(self.db,T,T+20,{"v5":.6,"hybrid":.2},dict(regime="normal"),None))
        self.assertFalse(a.save(self.db,T,T+40,{"v5":.8},dict(regime="normal"),None))
        s=a.summarize(self.db,T+40)
        self.assertAlmostEqual(s["live"]["scores"]["adaptive"],.4)
        self.assertEqual(s["stats"]["adaptive"]["n"],0)
        j.settle(self.db,T,98,T+915)
        s=a.summarize(self.db,T+920)
        self.assertEqual((s["stats"]["adaptive"]["hits"],s["stats"]["adaptive"]["v5_hits"]),(1,0))
        self.assertEqual(s["stats"]["adaptive"]["n"],1)
        self.assertIsNone(s["live"])
    def test_no_future_labels_or_late_save(self):
        self.add(T);a.save(self.db,T,T+21,{"v5":.55},{} ,None)
        j.settle(self.db,T,101,T+930)
        self.assertFalse(a.previous(self.db,T+900))
        self.assertEqual(len(a.previous(self.db,T+1800)),1)
        self.add(T+900)
        self.assertFalse(a.save(self.db,T+900,T+960,{"v5":.55},{},None))
        self.assertFalse(a.save(self.db,T+900,T+920,{"v5":.55},{},None,clock=lambda:T+960))
        self.assertTrue(a.save(self.db,T+900,T+920,{"v5":.55},{},None))
        self.assertEqual(a.summarize(self.db,T+921)["live"]["learning_n"],0)
    def test_weights_and_calibration(self):
        hist=[(dict(raw={"v5":.9,"hybrid":.4},context={"regime":"normal"},flow=None),0)]*110
        result=a.compose({"v5":.9,"hybrid":.4},{"regime":"normal"},None,hist)
        self.assertLess(result["weights"]["v5"],result["weights"]["hybrid"])
        self.assertLess(result["calibrated"]["v5"],.9)
        self.assertAlmostEqual(sum(result["weights"].values()),1.)
        self.assertIsNone(a.compose({"v5":float("nan")},{},None,[]))
    def test_real_flow_minimum(self):
        flow=dict(imbalance=.6,volume=10,trades=30,cvd=6)
        raw={"research_flow":{"60":flow}}
        self.assertEqual(a.read_flow(raw),flow)
        self.assertIsNone(a.read_flow({"research_flow":{"60":None}}))
        hist=[(dict(raw={"v5":.6},context={},flow=flow),1)]*100
        self.assertNotIn("flow",a.compose({"v5":.6},{},flow,hist[:99])["raw"])
        self.assertIn("flow",a.compose({"v5":.6},{},flow,hist)["raw"])
    def test_api_hides_expired_or_stale(self):
        self.add(T);a.save(self.db,T,T+21,{"v5":.55},{},None)
        with tempfile.TemporaryDirectory() as d,patch("backend.v5.routes.ROOT",Path(d)),patch("backend.v5.routes.time") as tm:
            Path(d,"status.json").write_text(json.dumps(dict(updated=T+25,adaptive=a.summarize(self.db,T+25))))
            for tick,visible in [(T+26,True),(T+48,False),(T+900,False)]:
                tm.time.return_value=tick
                self.assertEqual(bool(status(Response())["adaptive"]["live"]),visible)


class Neural(unittest.TestCase):
    def test_future_and_gap(self):
        p={T-i*900:100+i*.1 for i in range(17)}
        x,ctx=q.inputs(p,T)
        self.assertEqual(x.shape,(16,3))
        first=q.predict(q.seed()["weights"],x)
        p[T+900]=10000
        self.assertEqual(first,q.predict(q.seed()["weights"],q.inputs(p,T)[0]))
        self.assertTrue(all(0<=x<=1 for x in first.values()))
        p.pop(T-900)
        self.assertIsNone(q.inputs(p,T))

    def test_export_matches_torch(self):
        try:
            import torch
        except ImportError:
            self.skipTest("torch unavailable")
        from torch import nn
        from torch.nn import functional as F
        x=np.random.default_rng(3).normal(size=(16,3))
        w=q.seed()["weights"]
        t=torch.tensor(x,dtype=torch.float32)[None]
        conv1=nn.Conv1d(3,8,3);conv2=nn.Conv1d(8,8,3,dilation=2);out=nn.Linear(8,1)
        for m,name in [(conv1,"a"),(conv2,"b"),(out,"out")]:
            m.load_state_dict({s:torch.tensor(w["tcn"][name+"."+s]) for s in ("weight","bias")})
        h=F.relu(conv1(F.pad(t.transpose(1,2),(2,0))))
        y=F.relu(conv2(F.pad(h,(4,0))))
        result=q.predict(w,x)
        self.assertAlmostEqual(result["tcn"],float(torch.sigmoid(out(y[:,:,-1]))[0]),places=5)
        lstm=nn.LSTM(3,8,batch_first=True);out=nn.Linear(8,1)
        lstm.load_state_dict({k[2:]:torch.tensor(v) for k,v in w["lstm"].items() if k.startswith("r.")})
        out.load_state_dict({k[4:]:torch.tensor(v) for k,v in w["lstm"].items() if k.startswith("out.")})
        self.assertAlmostEqual(result["lstm"],float(torch.sigmoid(out(lstm(t)[0][:,-1]))[0]),places=5)


class Worker(unittest.IsolatedAsyncioTestCase):
    async def test_adapt_independent_and_matching(self):
        for compatible in (True,False):
            db=j.init(":memory:",T)
            self.addCleanup(db.close)
            e=worker.Experiment(db,None,None)
            self.assertTrue(j.save(db,T,T+2,data()))
            e.sequence_model=q.seed()
            recent=[(T-i*60,100,101,99,100,2) for i in range(241,0,-1)]
            e.sequence_input=(T,recent,100)
            payload=dict(status="ok",ticker=f"BTCUSD-FIXED15M-{T}",
                target="coinbase_direction_fixed_15m",reference_price=100 if compatible else 101,
                reference_time=T,due=T+900,horizon_seconds=900,generated_at=T+3,prediction={"up":40},
                research_flow={"60":{"imbalance":.5,"volume":4,"trades":8,"cvd":2}})
            with patch.object(worker,"time") as tm,patch.object(j,"read_base",return_value=payload):
                tm.time.return_value=T+20
                await e.adapt()
                tm.time.return_value=T+28
                await e.adapt()
            result=a.summarize(db,T+30)
            live=result["live"]
            self.assertEqual(bool(live["flow"]),compatible)
            self.assertEqual("hybrid" in live["components"],compatible)
            self.assertIn("tcn",live["components"])
            self.assertEqual(live["made"],T+20)
            self.assertEqual(db.execute("select count(*) from adaptive_calls").fetchone()[0],1)
            self.assertEqual(j.summarize(db,T+30)["live"]["directions"]["v5"],"SUBE")
