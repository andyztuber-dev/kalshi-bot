import unittest
import sqlite3
import tempfile
from pathlib import Path
from unittest.mock import patch
from backend.v5 import lab

class LabTest(unittest.TestCase):
    def test_cutoff(self):
        for m in lab.modes:
            t=90000
            vals=[(t+i*60,100,102,99,100 if i<0 else 101,1) for i in range(-61,m+2)]
            votes=dict.fromkeys(lab.pool,.6)
            r=lab.evaluate(vals,t,m,100,votes)
            self.assertEqual(r['signal'],1)
            self.assertEqual(r,lab.evaluate(vals[:-2],t,m,100,votes))
            self.assertIsNone(lab.evaluate(vals[:-3],t,m,100,votes))
            self.assertIsNone(lab.evaluate(vals,t,m,100,{})['signal'])
            self.assertIsNone(lab.evaluate(vals,t,m,103,votes))
            vals[-3]=(t+(m-1)*60,100,102,99,100.5,1)
            self.assertTrue(lab.evaluate(vals,t,m,100,votes)['retreat'])
    def test_lock(self):
        db=sqlite3.connect(':memory:')
        self.addCleanup(db.close)
        lab.init(db)
        self.assertFalse(lab.write(db,900,5,1199,{}))
        self.assertTrue(lab.write(db,900,5,1202,{}))
        self.assertFalse(lab.write(db,900,5,1203,{}))
        self.assertFalse(lab.write(db,900,5,1245,{}))
    def test_compare(self):
        rows=[dict(actual=y,signal=x,others={'a':0}) for x,y in [(1,1),(None,1),(1,None),(1,0),(0,0)]]
        self.assertEqual(lab.compare(rows),{'a':dict(n=3,hits=2,v9=2)})
    def test_report(self):
        with tempfile.TemporaryDirectory() as path,patch.object(lab,'ROOT',Path(path)):
            db=sqlite3.connect(lab.ROOT/'v9.sqlite3')
            lab.init(db)
            lab.write(db,900,5,1203,dict(ref=100,baseline=1,signal=1))
            db.close()
            db=sqlite3.connect(lab.ROOT/'journal.sqlite3')
            db.executescript("""CREATE TABLE calls(t,final,checked);
               CREATE TABLE close_review(t,checked,verified);
               CREATE TABLE weighted_hour_calls(t,score,made,reference);
               CREATE TABLE microstructure_calls(t,score,reference);
               CREATE TABLE delayed_calls(t,delay,made,data);
               INSERT INTO calls VALUES(900,101,1801);
               INSERT INTO delayed_calls VALUES(900,5,1201,'{"ref":100,"scores":{"v5":0.1},"picks":{}}');""")
            db.close()
            self.assertEqual(lab.report(1500)['summary'][5]['closed'],0)
            self.assertEqual(lab.report(1810)['summary'][5]['pairs']['5/v5'],dict(n=1,hits=0,v9=1))
    def test_stale(self):
        with self.assertRaises(ValueError):
            lab.parse('degen',{'overall':{},'stale':True},123)
        row=dict(horizon='15m',window_end='1970-01-01T00:15:00Z',call=dict(side='down',at='1970-01-01T00:04:00Z'))
        self.assertEqual(lab.parse('terry',dict(markets=[row]),500)['signal'],0)
        with self.assertRaises(ValueError):
            lab.parse('terry',dict(markets=[row]),900)
