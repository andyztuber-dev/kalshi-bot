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
