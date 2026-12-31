import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from fastapi import Response
from backend.v5 import v12 as v, v12_routes as routes


class V12(unittest.TestCase):
    def test_thresholds(self):
        for p,status,side in [(.64,'Sin señal',None),(.65,'Media',1),(.2,'Fuerte',0),(.9,'Excepcional',1)]:
            self.assertEqual(v.classify(p),(status,side))

    def test_capture(self):
        db=sqlite3.connect(':memory:')
        v.init(db)
        for d in v.CUTS:
            self.assertEqual(v.save(db,0,d,d+.1,dict(signal=1)),1)
            self.assertEqual(v.save(db,0,d,d+.2,dict(signal=0)),0)
        self.assertEqual(db.execute("SELECT sum(json_extract(data,'$.signal')) FROM marks").fetchone()[0],4)
        with self.assertRaises(sqlite3.IntegrityError):
            v.save(db,900,169,1070,{})
        db.close()

    def test_model(self):
        samples=[([i%2]*7,i%2) for i in range(120)]
        self.assertIsNone(v.fit(samples[:-1]))
        model=v.fit(samples)
        self.assertIsNotNone(model)
        markets={k:v.Market() for k in v.feeds}
        for k,m in markets.items():
            if k=="Bybit futures": continue
            m.quote(1000,[100,2],[100.1,1])
            m.fill(1000,1000,100,1,True)
        s=v.observe(markets,1000)
        self.assertEqual(s['venues'],6)
        tape=[(i/10,99.9) for i in range(10001)]
        raw=dict.fromkeys(v.POOL,.6)
        for d in v.CUTS:
            row=v.decision(s,99,raw,.001,tape,d,(120,model))
            self.assertEqual(len(row['x']),7)
            self.assertEqual(len(row['moves']),11)
            self.assertTrue(0<=row['p']<=1)
            self.assertEqual(v.decision(s,99,raw,.001,tape,d,(0,None))['status'],'En aprendizaje')
            self.assertFalse(v.features(s,99,{},.01,tape,d))
        self.assertFalse(v.features(v.observe(markets,1025),99,raw,.01,tape,169))

    def test_settle_and_history(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            src=root/'journal.sqlite3'
            db=sqlite3.connect(src)
            db.executescript("""CREATE TABLE calls(t,data,final,checked);
                CREATE TABLE recovery_calls(t,data,final,checked);
                INSERT INTO calls VALUES(0,'{"reference":100}',101,905);""")
            db.close()
            original=src.read_bytes()
            with patch.object(v,'ROOT',root),patch.object(routes,'ROOT',root):
                db=sqlite3.connect(root/'v12.sqlite3')
                v.init(db)
                v.save(db,0,169,169.1,dict(ref=100,signal=1))
                v.settle(db,904)
                self.assertIsNone(routes.history(Response())[0]['final'])
                v.settle(db,906)
                self.assertEqual(routes.history(Response())[0]['final'],101)
                db.close()
                self.assertEqual(src.read_bytes(),original)

    def test_resume(self):
        db=sqlite3.connect(':memory:')
        v.init(db)
        v.save(db,0,169,169.1,dict(signal=1))
        v.checkpoint(db,[(1,45),(100,51),(940,52),(1002,60)],1000,0)
        self.assertEqual(v.restore(db,1001),[(1,45),(100,51),(940,52)])
        v.checkpoint(db,[],1200,1000)
        self.assertEqual(v.restore(db,1200),[(940,52)])
        self.assertEqual(db.execute('SELECT count(*) FROM marks').fetchone()[0],1)
        db.close()

    def test_history_priors(self):
        slots={i:dict(v5=dict(reference=100,actual=1,probability=.8),
                      v6=dict(reference=100,actual=1,probability=.2),
                      flow=dict(reference=102,actual=1,probability=.95))
               for i in range(120)}
        priors=v.reliability(slots)
        self.assertEqual(priors['v5']['weight'],1.5)
        self.assertEqual(priors['flow']['n'],0)
        self.assertEqual(priors['v6']['weight'],1.)
        self.assertIsNone(v.fit([]))

    def test_missing_reason(self):
        s=dict(price=100,venues=6,volume=2,time=1500)
        self.assertEqual(v.missing(s,100,dict.fromkeys(v.POOL,.5),.1,[(1440,100)]),
                         ['Falta la referencia de 15 min'])
