import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from backend.v5 import journal, hour_selector, historical_hour, weighted_hour, v6, v7, paired_audit


class TestV7(unittest.TestCase):
    t = 1800000000

    def setUp(self):
        self.db = journal.init(":memory:",self.t)
        self.addCleanup(self.db.close)
        for module in (hour_selector,weighted_hour,historical_hour,v7):
            module.init(self.db)

    def add(self,t,actual=None):
        db = self.db
        y = (t//900)%2
        raw = dict(hybrid=.45,tcn=.6 if y else .4,lstm=.49,xgb=.45,pressure=.47)
        db.execute("INSERT INTO calls(t,made,data,base) VALUES(?,?,?,?)",
            (t,t+2,json.dumps(dict(reference=100,v5=.45,cat=.51)),.45))
        db.execute("INSERT INTO blend_calls VALUES(?,?,?,?)",(t,t+3,t+2,.45))
        db.execute("INSERT INTO adaptive_calls VALUES(?,?,?)",
            (t,t+3,json.dumps(dict(raw=raw,adaptive=.52,hybrid_adaptive=.47,
                context=dict(trend="alcista",regime="normal")))))
        v6.save(db,t,t+3,100,dict(score=.49 if not y else .51,price_score=.49,
                transformer_score=.48,features={},mode="price_attention"))
        if actual is not None:
            for table in ("calls","v6_calls"):
                db.execute("UPDATE "+table+" SET final=?,checked=? WHERE t=?",
                           (101 if actual else 99,t+910,t))
        db.commit()

    def test_selection_and_retention(self):
        t,db = self.t,self.db
        for i in range(1,110):
            self.add(t-i*900,(t//900-i)%2)
        self.add(t)
        self.assertFalse(v7.open_call(db,t+3))
        self.assertFalse(v7.open_call(db,t+4,lambda:t+60))
        for module in (hour_selector,weighted_hour,historical_hour,v7):
            self.assertTrue(module.open_call(db,t+4),module.__name__)
        v7.init(db)
        self.assertFalse(v7.open_call(db,t+5))
        result = v7.summary(db,t+10)
        self.assertEqual(result["common"]["n"],0)
        self.assertEqual(result["live"]["model"],"tcn")
        e = result["live"]["evidence"]
        self.assertEqual(e["global_n"],108)
        self.assertEqual(e["ranks"]["tcn"]["similar_n"],108)
        self.assertNotIn("transformer",e["ranks"])
        self.assertEqual(e["shadow"]["transformer"]["up"],0)
        self.assertAlmostEqual(sum(e["weights"]),1)
        db.execute("UPDATE v6_calls SET final=99,checked=? WHERE t=?",(t+910,t))
        self.assertEqual(v7.summary(db,t+905)["common"]["n"],0)
        s = v7.summary(db,t+920)
        self.assertEqual(s["trial30"],s["common"])
        self.assertEqual(s["common"]["n"],1)
        self.assertEqual(s["common"]["v7"],1)
        self.assertEqual(s["shadow"]["transformer"]["raw"],1)
        db.execute("UPDATE weighted_hour_calls SET reference=102 WHERE t=?",(t,))
        self.assertEqual(v7.summary(db,t+920)["common"]["n"],0)
        self.assertEqual(db.execute("SELECT count(*) FROM calls").fetchone()[0],110)

    def test_unavailable_and_fallback(self):
        db,t = self.db,self.t
        self.assertFalse(v7.open_call(db,t+40))
        v6.save(db,t,t+25,101,dict(score=.4,price_score=.4,features={}))
        self.assertFalse(v7.open_call(db,t+34))
        self.assertFalse(v7.open_call(db,t+60))
        self.assertTrue(v7.open_call(db,t+35))
        self.assertEqual(v7.summary(db,t+40)["live"]["model"],"v6")

    def test_mismatch(self):
        db,t = self.db,self.t
        self.add(t,1)
        db.execute("UPDATE v6_calls SET reference=99, final=102")
        self.assertFalse(v7.open_call(db,t+35))
        audit = paired_audit.summarize(db,t+920)
        self.assertEqual(audit["mismatches"],dict(reference=1,close=1))
        self.assertEqual(audit["all"]["n"],0)

    def test_calibration(self):
        self.assertTrue(v7.calibration([(.49,1),(.47,0)]*45)[1])
        self.assertFalse(v7.calibration([(.48,1),(.48,0)]*45)[1])
        self.assertFalse(v7.calibration([(.49,0),(.47,1)]*15+[(.49,1),(.47,0)]*30)[1])

    def test_file_snapshot(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root)/"journal.sqlite3"
            db = journal.init(path,self.t)
            v6.save(db,self.t,self.t+10,100,dict(score=.4))
            v7.init(db)
            v7.init(db)
            db.close()
            snap = sqlite3.connect(str(path)+".pre-v7")
            self.assertEqual(snap.execute("SELECT count(*) FROM v6_calls").fetchone()[0],1)
            self.assertEqual(snap.execute("PRAGMA quick_check").fetchone()[0],"ok")
            snap.close()
