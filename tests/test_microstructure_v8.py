"""Synthetic tests of causality, persistence and like-for-like comparison."""
import json
import sqlite3
import unittest
from types import SimpleNamespace
from backend.v5 import microstructure as m, history_panel

def fixture(n=300):
    db=sqlite3.connect(":memory:")
    db.row_factory=sqlite3.Row
    db.executescript("""
    CREATE TABLE calls(t INTEGER PRIMARY KEY,made REAL,data TEXT,final REAL,checked REAL,base REAL);
    CREATE TABLE v6_calls(t INTEGER PRIMARY KEY,made REAL,reference REAL,data TEXT,final REAL,checked REAL);
    CREATE TABLE adaptive_calls(t INTEGER PRIMARY KEY,made REAL,data TEXT);
    CREATE TABLE trial_calls(t INTEGER PRIMARY KEY,made REAL,xgb REAL,pressure REAL,imbalance REAL,combined_at REAL,three REAL,four REAL,five REAL);
    CREATE TABLE blend_calls(t INTEGER PRIMARY KEY,made REAL,score REAL);
    CREATE TABLE recovery_calls(t INTEGER PRIMARY KEY,made REAL,data TEXT,final REAL,checked REAL);
    """)
    for table in history_panel.SELECTORS.values():
        db.execute(f"CREATE TABLE {table}(t INTEGER PRIMARY KEY,made REAL,reference REAL,model TEXT,score REAL,evidence TEXT)")
    m.init(db)
    for i in range(n):
        t=(100000+i)*900
        y=i%2
        price=100+(-1 if not y else 1)
        p=.7 if y else .3
        c=dict(reference=100,v5=p,cat=p*.9+.05,tree_cat=p,tree_light=p,regime=i%3-1,momentum=y-.5)
        v=dict(score=p,transformer_score=p,features=dict(volatility=i%7+1,regime=1.1,flow_60=y-.5,return_15=y-.5))
        a=dict(raw=dict(hybrid=p),adaptive=p,hybrid_adaptive=p,flow=dict(imbalance=y-.5,volume=2,cvd=2*y-1,trades=10))
        db.execute("INSERT INTO calls VALUES(?,?,?,?,?,?)",(t,t+10,json.dumps(c),price,t+910,p))
        db.execute("INSERT INTO v6_calls VALUES(?,?,?,?,?,?)",(t,t+15,100,json.dumps(v),price,t+910))
        db.execute("INSERT INTO adaptive_calls VALUES(?,?,?)",(t,t+20,json.dumps(a)))
        db.execute("INSERT INTO trial_calls VALUES(?,?,?,?,?,?,?,?,?)",(t,t+12,p,p,y-.5,None,None,None,None))
    db.commit()
    return db,(100000+n+1)*900

class TestMicrostructure(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.db,cls.cutoff=fixture()
        cls.rows=m.training_rows(cls.db,cls.cutoff)
        cls.fitted=m.fit(cls.rows,cls.cutoff)
    @classmethod
    def tearDownClass(cls):
        cls.db.close()
    def test_no_future_features(self):
        t=self.rows[0]["t"]
        row=m.raw_rows(self.db,t,t+900)[0]
        a=m.features(row,t+10)
        b=m.features(row,t+21)
        self.assertFalse(a["flow"])
        self.assertTrue(b["flow"])
        self.assertIsNone(a["x"][m.FEATURE_NAMES.index("v6_flow_60")])
        self.assertIsNone(m.features(row,t+9))
    def test_temporal_fit_and_pairs(self):
        a,b,c=m.partitions(self.rows)
        self.assertLessEqual(max(r["checked"] for r in a),b[0]["t"])
        self.assertLessEqual(max(r["checked"] for r in b),c[0]["t"])
        report=self.fitted.report
        self.assertEqual(report["test"]["challenger"]["n"],len(c))
        self.assertEqual(report["test"]["pairs"]["v5"]["n"],len(c))
        self.assertEqual(report["test"]["pairs"]["backup"]["n"],0)
        self.assertTrue(.25<=self.fitted.weight<=.75)
    def test_immutable_and_matched_report(self):
        db,cutoff=fixture(1)
        t=cutoff
        c=dict(reference=100,v5=.7,cat=.6,tree_cat=.7,tree_light=.6,momentum=.1,regime=1)
        db.execute("INSERT INTO calls VALUES(?,?,?,?,?,?)",(t,t+10,json.dumps(c),None,None,.6))
        db.commit()
        f=m.features(m.raw_rows(db,t,t+900)[0],t+30)
        self.assertFalse(m.save(db,t,t+60,SimpleNamespace(asof=t),f,.7,.6,.8))
        self.assertTrue(m.save(db,t,t+30,SimpleNamespace(asof=t),f,.7,.6,.8))
        self.assertFalse(m.save(db,t,t+35,SimpleNamespace(asof=t),f,.1,.1,.1))
        self.assertEqual(db.execute("SELECT score FROM microstructure_calls").fetchone()[0],.7)
        db.execute("UPDATE calls SET final=101,checked=? WHERE t=?",(t+910,t))
        # Selector has a different reference; never compare merely coincident direction.
        v=dict(score=.9,features={})
        db.execute("INSERT INTO v6_calls VALUES(?,?,?,?,?,?)",(t,t+12,99,json.dumps(v),101,t+910))
        db.commit()
        r=m.report(db,t+920)
        self.assertEqual(r["stats"]["hits"],1)
        self.assertEqual(r["pairs"]["v5"]["n"],1)
        self.assertEqual(r["pairs"]["v6"]["n"],0)
        db.close()
    def test_conflicting_close_and_old_api_unchanged(self):
        db,cutoff=fixture(1)
        t=(100000)*900
        db.execute("UPDATE v6_calls SET final=102 WHERE t=?",(t,))
        db.commit()
        self.assertIsNone(m.actual(m.raw_rows(db,t,t+900)[0],cutoff,{}))
        old=history_panel.windows(db,t,t+900,cutoff)
        self.assertNotIn("reference",old[t]["v5"])
        db.close()

if __name__=="__main__":
    unittest.main()
