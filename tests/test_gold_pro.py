import unittest
from unittest.mock import patch
from backend import gold, gold_pro

class GoldPanelTests(unittest.TestCase):
    def test_freeze_and_missing(self):
        t=1797984000
        t-=t%900
        db=gold.connect(':memory:')
        self.addCleanup(db.close)
        with patch.object(gold,'weekend',return_value=False):
            for a,p in [(t-900,10),(t,11),(t+10,12)]:
                gold.record(db,dict(ts=a,price=p),a,lambda:a)
        self.assertEqual(gold.snapshot(db,t+11)['bars'][-1][1:],(11,12,11,12))
        with patch.object(gold_pro.time,'time',return_value=t+12),patch.object(gold_pro,'fit_prices',return_value={'xgb':.7}) as fit:
            row=gold_pro.refresh(db)['rows'][0]
            self.assertEqual(row['ref'],11)
            self.assertEqual(row,gold_pro.refresh(db)['rows'][0])
            fit.assert_called_once()
        with patch.object(gold_pro.time,'time',return_value=t+970):
            m=gold_pro.refresh(db)['models']['xgb']
            self.assertEqual((m['missing'],m['n'],m['hits']),(1,0,0))
        db.execute('insert into refs values(?,?,?,?)',(t+900,11,t+900,t+900))
        m=gold_pro.refresh(db)['models']['xgb']
        self.assertEqual((m['missing'],m['n'],m['hits']),(0,1,0))

    def test_select(self):
        rows=[dict(t=90000-i*900,hour='12',ref=1,final=2 if i else None,scores={'hybrid':.7,'empirical':.2}) for i in range(7)]
        scores,choices=gold_pro.select(rows,{})
        self.assertEqual(choices['weighted_hour'],'hybrid')
        self.assertEqual(scores['weighted_hour'],.7)
        self.assertNotIn('depth',scores)
        self.assertNotIn('weighted_hour',gold_pro.select(rows[:4],{})[0])
