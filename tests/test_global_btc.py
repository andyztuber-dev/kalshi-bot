import sqlite3
import unittest
from unittest.mock import patch
from backend.v5.global_btc import Market,feeds,WINDOW,forecast,snapshot,record,compare,init


class GlobalTests(unittest.TestCase):
    def setUp(self):
        self.m={k:Market() for k in feeds}
        self.t=WINDOW*900
        self.points=[]
        for s in range(self.t-WINDOW,self.t):
            for k in ('Coinbase','Kraken'):
                self.m[k].quote(s,[90000,4],[90001,1])
                self.m[k].fill(s,s,90001,2,True)
            self.points.append(snapshot(self.m,s+.97))

    def test_causal(self):
        a=forecast(self.points,self.m,self.t)
        self.assertEqual(a['signal'],1)
        self.assertEqual(a['cvd'],WINDOW*4)
        self.m['Coinbase'].fill(self.t,self.t,100,1e7,False)
        self.assertEqual(a,forecast(self.points,self.m,self.t))

    def test_gaps(self):
        self.assertIsNone(forecast(self.points[10:],self.m,self.t)['signal'])
        self.assertIsNone(forecast(self.points[:-2],self.m,self.t)['signal'])
        self.assertIsNone(snapshot(self.m,self.t+10)['price'])

    def test_fixed(self):
        db=sqlite3.connect(':memory:')
        init(db)
        with patch('backend.v5.global_btc.time.time',return_value=self.t+.1):
            for period in (900,1068):
                record(db,self.points,self.m,self.t,period)
                record(db,self.points[-1:],self.m,self.t,period)
        self.assertEqual(db.execute('SELECT count(*) FROM forecasts').fetchone()[0],2)
        self.assertEqual(db.execute('SELECT count(*) FROM marks').fetchone()[0],1)
        db.close()

    def test_pairs(self):
        rows=[dict(t=1,signal=1,actual=1,ref=10),dict(t=2,signal=0,actual=None)]
        a=compare(rows,{1:{str(x):dict(reference=x,signal=0,actual=1) for x in (10,11)}})
        self.assertEqual(a['pairs'],{'10':dict(n=1,hits=1,other=0)})

    def test_sides(self):
        m=Market()
        m.receive('Coinbase',dict(type='match',time='1970-01-01T00:00:10Z',price='90000',size='2',side='sell'),10)
        self.assertEqual(m.rows[-1][1],2)
        m.receive('Bybit futures',dict(topic='allLiquidation.BTCUSDT',data=[dict(T=10000,p=90000,v=3,S='Buy')]),10)
        self.assertEqual(m.rows[-1][4],-3)
