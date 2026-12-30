import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from contextlib import closing
from unittest.mock import patch
import numpy as np
from backend.v5 import v10,v11
from backend.v5.v11_features import analyze,Sensor,SPOT,lead_lag
from backend.v5.v11_context import correlation


class TestV11(unittest.TestCase):
    def setUp(self):
        self.t=900000
        self.markets={k:Sensor() for k in v11.feeds}
        self.points=[dict(n=self.t-900+i/2,mids={k:50000+i*.02 for k in SPOT},
                          depth={'Bybit':(100,.5)},oi=1,provider='Binance',futures=True)
                     for i in range(1800)]

    def test_leader(self):
        rng=np.random.default_rng(673)
        x=rng.normal(0,.0001,(1800,6))
        x[1:,0]=x[:-1,1]
        effect,meta=lead_lag(50000*np.exp(np.cumsum(x,axis=0)))
        self.assertEqual(meta['leader'],'Kraken')
        self.assertEqual(meta['lag'],500)
        self.assertIsNotNone(effect)

    def test_cutoff(self):
        result=analyze(self.points,self.markets,self.t,[])
        self.assertIsNone(result['factors']['turn'])
        self.assertIn('regime',result['factors'])
        self.assertEqual(result['factors']['depth'],.5)
        self.markets['Coinbase'].fill(self.t,self.t,70000,400,False)
        self.assertEqual(result,analyze(self.points+[dict(n=self.t)],self.markets,self.t,[]))
        self.assertEqual(v11.decide(result)['signal'],1)
        json.dumps(result,allow_nan=False)

    def test_missing(self):
        self.points[-1]['mids'].pop('Kraken')
        self.assertIsNone(analyze(self.points,self.markets,self.t,[])['signal'])
        self.assertIsNone(analyze(self.points[:20],self.markets,self.t,[])['signal'])

    def test_absorption_and_fleeting(self):
        m=Sensor()
        m.quote(1,[50000,1],[50001,1])
        m.fill(1.2,1.2,50000,.5,False)
        m.quote(1.3,[50000,2],[50001,1])
        self.assertEqual(m.events[-1][3],.5)
        m.quote(1.4,[50000,20],[50001,1])
        m.quote(1.6,[50000,2],[50001,1])
        self.assertGreater(m.events[-1][5],0)

    def test_liquidation(self):
        f=self.markets['Bybit futures']
        for i in range(1,5):
            f.fill(self.t-i,self.t-i,49000,2,False,True)
        result=analyze(self.points,self.markets,self.t,[1.]*48)
        self.assertLess(result['factors']['cascade'],0)
        self.assertGreater(result['factors']['turn'],0)

    def test_pair(self):
        r=dict(t=900,ref=5,final=6,signal=1,y=1,without={'ofi':0})
        for d in (dict(y=None),dict(ref=7),dict(final=7),dict(signal=None)):
            self.assertEqual(v11.pair([r],{900:dict(r,**d)})['n'],0)
        a=v11.pair([r],{900:dict(r,signal=0)})
        self.assertEqual((a['v11'],a['v10'],a['n']),(1,0,1))
        self.assertEqual(a['ab']['ofi']['helped'],1)

    def test_readonly(self):
        t=self.t
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder)
            a,b,c=[root/k for k in ('journal.sqlite3','v10.db','v11.db')]
            with closing(sqlite3.connect(a)) as db,db:
                db.execute('CREATE TABLE calls(t,made,data,final,checked)')
                db.execute('CREATE TABLE v6_calls(t,final,checked)')
                db.execute('INSERT INTO calls VALUES(?,?,?,?,?)',(t,t+3,'{"reference":5}',6,t+901))
            with closing(sqlite3.connect(b)) as db:
                v10.init(db)
                v10.put(db,t,t+11,dict(signal=0,ref=5))
            originals=(a.read_bytes(),b.read_bytes())
            with closing(sqlite3.connect(c)) as db:
                v11.init(db)
                self.assertFalse(v11.save(db,t,t+4,dict(signal=1)))
                self.assertTrue(v11.save(db,t,t+.1,dict(signal=1)))
                self.assertFalse(v11.save(db,t,t+.2,dict(signal=0)))
            with patch.object(v11,'ROOT',root),patch.object(v10,'ROOT',root),patch.object(v11,'FILE',c),patch.object(v10,'FILE',b):
                self.assertEqual(v11.report(t+500)[0]['n'],0)
                self.assertEqual(v11.report(t+910)[0]['n'],1)
                self.assertEqual(originals,(a.read_bytes(),b.read_bytes()))
                with closing(sqlite3.connect(a)) as db,db:
                    db.execute('INSERT INTO v6_calls VALUES(?,?,?)',(t,4,t+901))
                self.assertEqual(v11.report(t+910)[0]['n'],0)

    def test_correlation(self):
        x={i:float(10+i**2) for i in range(30)}
        self.assertEqual(correlation(x,x),(1.,29,29))
