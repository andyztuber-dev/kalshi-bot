import unittest
import tempfile
from pathlib import Path
from unittest.mock import patch
from backend.v5 import v13_reference as ref, lab


class Reference(unittest.TestCase):
    def test_separate(self):
        with tempfile.TemporaryDirectory() as root,patch.object(ref,'ROOT',Path(root)):
            ref.record('terry',dict(end=900,signal=None),12)
            ref.record('terry',dict(end=900,signal=1),180)
            ref.record('terry',dict(end=900,signal=0),181)
            ref.record('range',dict(end=900,low=2,high=7),179.9)
            ref.record('range',dict(end=1800),1800)
            ref.record('range',dict(end=1799),1000)
            rows=[dict(t=0),dict(t=900)]
            ref.attach(rows)
            self.assertFalse(rows[0]['terry']['early'])
            self.assertEqual(rows[0]['terry']['signal'],1)
            self.assertTrue(rows[0]['range']['early'])
            self.assertEqual(rows[1],dict(t=900))
            self.assertEqual(len(list(Path(root).iterdir())),1)

    def test_chance(self):
        call=dict(at='1970-01-01T00:01:00Z',side='down',chance=.78)
        data=dict(markets=[dict(horizon='15m',window_end='1970-01-01T00:15:00Z',call=call)])
        self.assertEqual(lab.parse('terry',data,80)['chance'],.78)
        call['chance']=123
        self.assertIsNone(lab.parse('terry',data,80)['chance'])

    def test_forward(self):
        rows=[dict(t=i,p=.6,y=1,terry=dict(early=True,chance=.9,signal=1)) for i in range(21)]
        a,b=ref.evaluate(rows[::-1])
        self.assertEqual((a['checks'],b['checks']),(1,0))
        self.assertLess(a['brier'][1],a['brier'][0])
        self.assertAlmostEqual(a['brier'][0],.16)
