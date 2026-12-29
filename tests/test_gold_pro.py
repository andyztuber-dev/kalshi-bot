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

class GoldArchiveTests(unittest.TestCase):
    def test_archive_and_v8(self):
        db=gold.connect(':memory:')
        self.addCleanup(db.close)
        t=900000
        for i in range(242):
            a=t+i*900
            db.execute('INSERT INTO refs VALUES(?,?,?,?)',(a,100+i%2,a,a))
            db.execute('INSERT INTO signals VALUES(?,?,?,?,?)',(a,a,.8,.6,'test'))
        a=t+241*900
        with patch.object(gold_pro.time,'time',return_value=a+90):
            report=gold_pro.refresh(db)
        self.assertEqual((len(report['archive']),len(report['rows'])),(242,192))
        self.assertIsNone(gold_pro.challenger(db,a))
        for i in range(1,17):
            db.execute('INSERT INTO bars VALUES(?,?,?,?,?,?)',(a-i*60,1,1,1,1,a-i*60))
            db.execute('INSERT INTO gold_spreads VALUES(?,?)',(a-i*60,2))
        self.assertIsNone(gold_pro.challenger(db,a))
        x=gold_pro.quote_features(db,a)
        import json
        for i in range(240):
            db.execute('INSERT INTO gold_v8_inputs VALUES(?,?)',(t+i*900,json.dumps(x)))
        self.assertEqual(len(gold_pro.training(db,t+239*900)),239)
        self.assertTrue(0<gold_pro.challenger(db,a)<1)
