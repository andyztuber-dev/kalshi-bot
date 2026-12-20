import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from datetime import datetime
from fastapi import Response
from backend import gold as g


T=int(datetime.fromisoformat("2026-12-17T16:00:00+00:00").timestamp())


def payload(t,bid=3600,ask=3601):
    return json.dumps([dict(topo=dict(platform="SwissquoteLtd"),ts=t*1000,
        spreadProfilePrices=[dict(spreadProfile="prime",bid=bid,ask=ask)])])


class Gold(unittest.TestCase):
    def setUp(self):
        d=tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.path=Path(d.name)/"test.db"
        self.db=g.connect(self.path)
        self.addCleanup(self.db.close)

    def add(self,t,p=3600,delay=1,finish=2):
        q=g.quote(payload(t,p,p+.5),t+delay)
        g.record(self.db,q,t+delay,lambda:t+finish)

    def test_quote_quality(self):
        q=g.quote(payload(T),T)
        self.assertEqual(q["price"],3600.5)
        for raw in [payload(T,3610,3600),payload(T+30),payload(T,-1),payload(T,3600,1e9),
                    payload(T,float("nan")),payload(T).replace("prime","other")]:
            with self.assertRaises(ValueError):
                g.quote(raw,T)
        self.add(T,delay=18)
        self.add(T+61)
        self.assertIsNone(g.snapshot(self.db,T+70)["anchor"])

    def test_freeze_reopen_and_close(self):
        self.add(T)
        self.assertIsNone(g.snapshot(self.db,T+8)["live"])
        self.add(T+900,3610)
        first=g.snapshot(self.db,T+910)["live"]
        self.assertEqual(first["ref"],3610.25)
        self.add(T+912,3800)
        with_db=g.connect(self.path)
        self.addCleanup(with_db.close)
        self.assertEqual(g.snapshot(with_db,T+930)["live"],first)
        self.add(T+1800,3610)
        s=g.snapshot(with_db,T+1810)
        self.assertEqual(s["stats"]["n"],1)
        self.assertEqual(s["stats"]["hybrid"],int(first["hybrid"]<.5))
        self.assertEqual(s["history"][1]["final"],3610.25)
        self.assertEqual(s["stats"]["pending"],1)

    def test_no_late_or_backfilled_calls(self):
        self.add(T)
        self.add(T+900,finish=61)
        self.assertIsNone(g.snapshot(self.db,T+962)["live"])
        self.add(T+1800)
        self.add(T+3600)
        s=g.snapshot(self.db,T+3610)
        self.assertEqual((s["stats"]["missing"],s["stats"]["n"]),(1,0))
        self.assertIsNone(s["live"])

    def test_weekend_and_expiry(self):
        sat=T+2*86400
        self.add(sat)
        self.assertIsNone(g.snapshot(self.db,sat+10)["anchor"])
        self.add(T)
        self.add(T+900)
        obj=dict(g.snapshot(self.db,T+910),quote=g.quote(payload(T+910),T+910))
        with patch.object(g,"_state",obj),patch.object(g,"time") as tm:
            for stamp,visible in [(T+911,True),(T+950,False),(T+1801,False),(sat,False)]:
                tm.time.return_value=stamp
                self.assertEqual(bool(g.status(Response())['live']),visible)

    def test_chart_is_separate(self):
        raw=b'date,h,l,c,,h,l,c,\n"16:00:00 17-Dec-2026",1,2,3,,4,5,3600,\n'
        self.assertEqual(g.chart(raw,T),[(T,3600.)])
        self.assertFalse(g.chart(raw,T-5))
        self.assertIsNone(g.snapshot(self.db,T+1)["anchor"])

    def test_no_outside_dependency_during_scoring(self):
        with patch.object(g,'get',side_effect=AssertionError):
            for k in range(40):
                self.add(T+k*900,3600+k%5)
            s=g.snapshot(self.db,T+39*900+5)
            self.assertEqual(s["stats"]["n"],38)
            self.assertTrue(0<s["live"]["hybrid"]<1)
