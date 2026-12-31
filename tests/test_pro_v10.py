import json
import sqlite3
import tempfile
import unittest
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from unittest.mock import patch

from backend.v5 import v10


class V10Tests(unittest.TestCase):
    def setUp(self):
        self.t=900*1068
        self.d=dict(index=.4,volume=50,book=.45,liquidity=.3,cvd=35,large=2,depth=1,
                    liquidations=0,momentum=.002,acceleration=.001,oiChange=.01,rate=None,
                    dispersion=4,signal=1,venues=6)
        self.x=v10.vector(self.d,{})

    def test_immutable(self):
        db=sqlite3.connect(':memory:')
        self.addCleanup(db.close)
        v10.init(db)
        self.assertFalse(v10.put(db,self.t,self.t+19,dict(signal=1)))
        self.assertTrue(v10.put(db,self.t,self.t+.2,dict(signal=0)))
        self.assertFalse(v10.put(db,self.t,self.t+.3,dict(signal=1)))
        self.assertEqual(json.loads(db.execute('SELECT data FROM calls').fetchone()[0])['signal'],0)

    def test_market(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(v10,'ROOT',Path(tmp)):
            db=sqlite3.connect(Path(tmp)/'global-btc-v1.sqlite3')
            db.execute('CREATE TABLE forecasts(period,t,made,data)')
            db.execute('INSERT INTO forecasts VALUES(900,?,?,?)',(self.t,self.t+1,json.dumps(self.d)))
            db.commit()
            self.assertIsNone(v10.market(self.t,self.t+.5)[0])
            self.assertEqual(v10.market(self.t,self.t+2)[0][0]['venues'],6)
            db.execute('UPDATE forecasts SET data=?',(json.dumps(dict(self.d,venues=5)),))
            db.commit()
            self.assertIsNone(v10.market(self.t,self.t+2)[0])
            db.close()

    def test_parallel(self):
        with ProcessPoolExecutor(2,mp_context=v10.multiprocessing.get_context('spawn')) as pool:
            scores={k:.49 for k in v10.FAMILY}
            margins,_=v10.run_parallel(pool,scores,self.x,{})
            self.assertEqual(set(margins),set(scores))
            self.assertEqual(v10.consensus(margins),1)
            m,_=v10.run_parallel(pool,scores,[-x for x in self.x],{})
            self.assertEqual(v10.consensus(m),0)

    def test_history(self):
        row=dict(signal=1,y=1,ref=50000,x=self.x,scores=dict(v5=.4),margins=dict(v5=.1))
        rows=[row,dict(row,y=None),dict(signal=None)]
        a=v10.summary(rows)
        self.assertEqual(a['n'],1)
        self.assertEqual(a['pairs']['v5'],dict(n=1,base=0,globalHits=1,consensus=1))
        self.assertEqual(v10.fit(rows)['v5'][1],1)

    def test_cutoff(self):
        with patch.object(v10,'market',return_value=((self.d,{}),None)),patch.object(
                v10,'sources',return_value=(100,dict(v5=.6,cat=.7,xgb=.52))),ProcessPoolExecutor(2,mp_context=v10.multiprocessing.get_context('spawn')) as pool:
            self.assertIsNone(v10.attempt(pool,{},self.t,self.t+1)[0])
            a,_=v10.attempt(pool,{},self.t,self.t+17.8)
            self.assertEqual(a['signal'],1)
            self.assertIn('v8',a['missing'])

    def test_ready_without_late_v8(self):
        ready=dict.fromkeys(v10.CORE-{'v8'},.6)
        with patch.object(v10,'market',return_value=((self.d,{}),None)) as market, patch.object(
                v10,'sources',return_value=(100,ready)), patch.object(
                v10,'run_parallel',return_value=({'v5':.2},1)):
            self.assertIsNone(v10.attempt(None,{},self.t,self.t+.5)[0])
            market.return_value=((self.d,{'diffusion':.6}),None)
            result,_=v10.attempt(None,{},self.t,self.t+.6)
            self.assertEqual(result['missing'],['v8'])
            self.assertIn('diffusion',result['scores'])
            ready.pop('v7')
            self.assertIsNone(v10.attempt(None,{},self.t,self.t+4)[0])
            ready['v7']=.6
            market.return_value=((self.d,{}),None)
            self.assertIsNotNone(v10.attempt(None,{},self.t,self.t+3)[0])
