import unittest
from unittest.mock import patch
import httpx
from backend.v5 import lab


class External(unittest.TestCase):
    @patch.dict(lab.external,clear=True)
    def test_expiry(self):
        lab.external['range']=dict(status='ok',received=10,end=100,low=20,high=30)
        self.assertEqual(lab.failure('range',httpx.ReadTimeout(''),90,0,60),5)
        self.assertEqual(lab.external['range']['low'],20)
        lab.failure('range',lab.Expired(),100,1,60)
        self.assertNotIn('low',lab.external['range'])
        self.assertEqual(lab.external['range']['status'],'expired')

    @patch.dict(lab.external,clear=True)
    def test_limit(self):
        r=httpx.Response(429,headers={'Retry-After':'120'},request=httpx.Request('GET','https://example.org'))
        with self.assertRaises(httpx.HTTPStatusError) as err:
            r.raise_for_status()
        self.assertEqual(lab.failure('terry',err.exception,1,0,30),120)

    def test_no_signal(self):
        d=dict(markets=[dict(horizon='15m',window_end='1970-01-01T00:15:00Z',call=None)])
        self.assertIsNone(lab.parse('terry',d,800)['signal'])
        with self.assertRaises(lab.Expired):
            lab.parse('terry',d,900)
