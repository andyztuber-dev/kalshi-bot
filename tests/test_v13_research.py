import unittest
from backend.v5 import v13_research as v


class Research(unittest.TestCase):
    def test_models(self):
        chart=dict(t=0,updated=88,ref=100,chart=[[i,100+i%4] for i in range(89)])
        result=v.analyze(chart,88)
        self.assertEqual(result,v.analyze(chart,88))
        self.assertTrue(0<result['prob']<1)
        self.assertGreater(result['up'],result['down'])
        self.assertLess(result['band'][0],result['band'][1])
        self.assertIsNone(v.analyze(chart,99))
        del chart['chart'][50]
        self.assertIsNone(v.analyze(chart,88))

    def test_sample(self):
        block=dict(id='a'*64,height=10,timestamp=50)
        tx=[dict(vin=[dict(is_coinbase=True)]),dict(status=dict(block_hash=block['id']),
              vout=[dict(value=10_000_000_000)])]
        r=v.block_sample(block,tx,60)
        self.assertEqual((r['large'],r['count'],r['largest']),(1,1,100))
        block['id']='b'*64
        with self.assertRaises(ValueError):
            v.block_sample(block,tx,60)

    def test_live_band(self):
        market=dict(venues=6,volume=3,book=.1,cvd=1)
        chart=dict(t=0,updated=898,chart=[[i,100+i%4] for i in range(820,899)],market=market)
        tape={}
        a=v.dynamic(chart,898,tape)
        chart["chart"].append([899,103])
        b=v.dynamic(chart,899,tape)
        self.assertLess(a['low'],a['high'])
        self.assertNotEqual(a['high'],b['high'])
        self.assertIsNone(v.dynamic(chart,900,tape))
        chart.update(t=900,updated=900,chart=[[900,102]])
        self.assertIsNotNone(v.dynamic(chart,900,tape))
        market['venues']=2
        self.assertIsNone(v.dynamic(chart,900,tape))
        market['venues']=6
        self.assertIsNone(v.dynamic(chart,905,tape))
        self.assertIsNone(v.dynamic(chart,900,{}))

    def test_separate_history(self):
        import tempfile
        from pathlib import Path
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as tmp, patch.object(v,'ROOT',Path(tmp)):
            f=dict(start=900,end=1800,received=920,status='ok',low=80,high=120)
            b=dict(start=900,end=1800,updated=981,low=95,high=105)
            v.archive(dict(f,start=600,end=1500),b,982)
            rows=[dict(t=900,final=110)]
            self.assertEqual(v.coverage(rows)['n'],0)
            v.archive(f,b,982)
            v.archive(f,dict(b,high=115),983)
            self.assertEqual(v.coverage(rows),dict(n=1,blue=0,purple=1))
            self.assertEqual(v.archive(None,None,1900),f)
