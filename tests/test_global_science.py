import math
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from backend.v5 import global_science as g
from backend.v5.global_feed import Market


class Science(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        p=patch.object(g,'FILE',Path(tmp.name)/'test.db')
        p.start()
        self.addCleanup(p.stop)
        g.models.clear()
        self.t=900*1068
        self.points=[dict(time=self.t-i,price=50000+math.sin(i/30)*15,venues=3) for i in range(1068,0,-1)]
        self.d=dict(signal=1,index=.3,cvd=1,volume=10,large=0,book=.2,liquidity=.1,
                    momentum=.001,acceleration=.002,depth=10,liquidations=0,
                    oiChange=None,rate=None,dispersion=2,venues=3)

    def test_binance(self):
        m=Market()
        m.receive('Binance',{'data':dict(bids=[['49999','2']],asks=[['50000','1']])},10)
        m.receive('Binance',{'data':dict(T=10000,p='50000',q='3',m=True)},10)
        self.assertEqual(m.rows[-1][1],-3)
        self.assertEqual(len(m.levels),2)

    def test_causal(self):
        a=g.measure(self.points,self.t,900,self.d)
        self.assertEqual(a,g.measure(self.points+[dict(time=self.t,price=1,venues=4)],self.t,900,self.d))
        self.assertTrue(0<=a['entropy']<=1)
        self.assertNotEqual(a['sigma'],g.measure(self.points,self.t,1068,self.d)['sigma'])

    def test_independent(self):
        with patch.object(g.time,'time',return_value=self.t+.2):
            for period in (900,1068):
                g.save(self.points,self.t,period,self.d)
                g.save(self.points,self.t,period,self.d)
        rows=[dict(t=self.t,actual=1,signal=1)]
        self.assertEqual(g.report(rows,900,self.t+901)['n'],1)
        self.assertEqual(g.report(rows,1068,self.t+901)['n'],0)
        self.assertIsNone(rows[0]['science']['ai'])
        with g.closing(g.open_db()) as db:
            self.assertEqual(db.execute('SELECT COUNT(*) FROM runs').fetchone()[0],2)

    def test_training(self):
        data=[([i%2,i%7],i%2,i) for i in range(160)]
        self.assertIsNone(g.train(data[:-1]))
        model=g.train(data)
        self.assertGreater(g.predict(model,[1,2]),g.predict(model,[0,2]))
        self.assertIsNone(g.train([([0],0,i) for i in range(160)]))
