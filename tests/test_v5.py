import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch, AsyncMock, Mock
from datetime import datetime, timezone

import numpy as np
import pandas as pd
from fastapi import Response

from backend.v5 import coinbase, depth, journal as j, models, routes, worker

T=1800000000


def sample(t=T, score=.58):
    return dict(reference=100.,v5=score,cat=.42,group="clear",tree_cat=score,
                tree_light=score,regime=0,momentum=1,fitted=t-60,
                evidence=dict(level='collecting',n=0,hits=0))


def base(t=T):
    return dict(reference_price=100.,ticker=f"BTCUSD-FIXED15M-{t}",
                target='coinbase_direction_fixed_15m',generated_at=t+3,
                reference_time=t,due=t+900,prediction={"up":46})


def quotes():
    return [(T-i*60,99.,101.,98.,100.,5.) for i in range(300,0,-1)]


class Journal(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.path = Path(self.dir.name)/"journal.db"
        self.db = j.init(self.path,T)
        self.addCleanup(self.db.close)

    def test_signal_frozen_and_survives_restart(self):
        self.assertTrue(j.save(self.db,T,T+4,sample()))
        second = j.init(self.path,T+901)
        self.addCleanup(second.close)
        self.assertFalse(j.save(second,T,T+15,sample(score=.21)))
        self.assertEqual(j.summarize(second,T+55)['live']['directions']['v5'],'SUBE')
        self.assertIsNone(j.summarize(second,T+900)['live'])

    def test_late_early_invalid_and_retroactive(self):
        for t,made in [(T+10,T+10),(T,T+60),(T,T-1),(T-900,T-896)]:
            self.assertFalse(j.save(self.db,t,made,sample(t)))
        self.assertFalse(j.save(self.db,T,T+2,sample(score=float('nan'))))
        self.assertFalse(j.save(self.db,T,T+2,sample(t=T+120)))
        self.assertEqual(j.summarize(self.db,T+70)['missing'],1)

    def test_pair_reference_and_tie(self):
        j.save(self.db,T,T+2,sample())
        for p in [dict(ticker='wrong'),dict(generated_at=T+60),dict(target="other"),
                  dict(due=T+840),dict(reference_price=100.01),dict(reference_time=T+1)]:
            j.attach(self.db,T,{**base(),**p})
        j.settle(self.db,T,111,T+899)
        self.assertEqual(j.summarize(self.db,T+899)['pending'],1)
        j.settle(self.db,T,100,T+910)
        self.assertEqual(j.summarize(self.db,T+912)['unmatched'],1)
        j.attach(self.db,T,json.dumps(base()))
        j.settle(self.db,T,111,T+920)
        d = j.summarize(self.db,T+922)
        self.assertEqual((d['pairs'],d['base_only'],d['stats']['cat']['hits']),(1,1,1))
        self.assertEqual(d['history'][0]['actual'],'BAJA')
        self.assertEqual(d['stats']['mix']['n'],0)
        self.assertEqual(d['stats']['depth']['n'],0)

    def test_first_500_frozen_and_confidence_uses_only_known_closes(self):
        for i in range(502):
            t=T+i*900
            j.save(self.db,t,t+1,sample(t))
            j.attach(self.db,t,base(t))
            j.settle(self.db,t,101 if i<500 else 99,t+910)
        s=j.summarize(self.db,T+503*900)
        self.assertTrue(s['completed'])
        self.assertEqual((s['pairs'],s['v5_only'],s['stats']['v5']['hits']),(500,500,500))
        self.assertEqual(j.evidence(self.db,sample(),T+900)['n'],0)
        self.assertEqual(j.evidence(self.db,sample(),T+100*900)['level'],'collecting')
        self.assertEqual(j.evidence(self.db,sample(),T+101*900)['level'],'positive')
        self.assertEqual(j.evidence(self.db,sample(score=.32),T+101*900)['n'],0)

    def test_offline_signal_removed(self):
        j.save(self.db,T,T+2,sample())
        temp=Path(self.dir.name)
        (temp/'status.json').write_text(json.dumps(dict(j.summarize(self.db,T+3),updated=T+3)))
        with patch.object(routes,'ROOT',temp),patch.object(routes.time,'time',return_value=T+35):
            d=routes.status(Response())
            self.assertIsNone(d['live'])
            self.assertEqual(d['status'],'stale')


class Data(unittest.TestCase):
    def test_future_candle_cannot_change_input(self):
        rows=quotes()
        regular=models.frame(rows,60,T)
        future=models.frame(rows+[(T,110,200,80,120,150)],60,T)
        pd.testing.assert_frame_equal(regular,future)
        self.assertEqual(regular.index[-1],T)
        self.assertEqual(len(models.features(regular)[0].tail(1)),1)
        broken=models.frame(rows[:-1],60,T)
        self.assertTrue(np.isnan(broken.close.iloc[-1]))

    def test_book_requires_both_sides_and_no_future(self):
        stamp=T-2
        book=dict(product_id='BTC-USD',time=datetime.fromtimestamp(stamp,timezone.utc).isoformat(),
                  asks=[dict(price=101+i,size=2.) for i in range(10)],
                  bids=[dict(price=99-i,size=.4) for i in range(10)])
        with self.assertRaises(ValueError):
            depth.parse(dict(pricebook=book),T+10)
        _,_,x=depth.parse(dict(pricebook=book),T-1)
        seq=[(stamp-i*4,stamp-i*4+1,x) for i in range(31,-1,-1)]
        self.assertEqual(depth.decode(depth.sequence(seq,T)).shape,(32,40))
        self.assertIsNone(depth.sequence(seq[:-1]+[(T,T,x)],T))
        self.assertIsNone(depth.sequence(seq,T+60))
        self.assertIsNone(depth.fit([(b"",0)]*999))
        with self.assertRaises(ValueError):
            depth.parse(dict(pricebook={**book,"product_id":"ETH-USD"}),T-1)


class Integration(unittest.IsolatedAsyncioTestCase):
    async def test_coinbase_only_and_drop_open_candle(self):
        client=AsyncMock()
        rows=[dict(start=t,open='99',high='101',low='98',close='100',volume='2') for t in [T-60,T]]
        client.get.return_value=Mock(json=lambda:dict(candles=rows))
        result=await coinbase.candles(client,T-60,T,60)
        self.assertEqual([r[0] for r in result],[T-60])
        self.assertEqual(client.get.call_args.args[0],
                         "https://api.coinbase.com/api/v3/brokerage/market/products/BTC-USD/candles")

    async def test_worker_forecast_without_output_leak_and_delayed_response(self):
        db=j.init(':memory:',T)
        self.addCleanup(db.close)
        w=worker.Experiment(db,None,None)
        w.models=Mock()
        w.models.predict.return_value=sample()
        with patch.object(coinbase,"candles",new_callable=AsyncMock,return_value=quotes()), \
             patch.object(j,"read_candles",return_value=[]), \
             patch.object(worker,'time') as tm:
            tm.time.side_effect=[T+2,T+62]
            await w.opening()
            self.assertFalse(db.execute("SELECT count(*) FROM calls").fetchone()[0])
            tm.time.side_effect=None
            tm.time.return_value=T+6
            await w.opening()
            await w.opening()
            self.assertEqual(w.models.predict.call_count,2)
            with patch.object(j,"read_base",return_value=base()):
                await w.match()
            self.assertEqual(w.snapshot()['live']['directions']['base'],'BAJA')
            tm.time.return_value=T+915
            with patch.object(coinbase,"candles",new_callable=AsyncMock,return_value=[(T+840,90,103,89,101,4)]):
                await w.settle()
            self.assertEqual(w.snapshot()['v5_only'],1)


class ModelReplay(unittest.TestCase):
    def test_fit_and_generate_from_completed_prices(self):
        rng=np.random.default_rng(40)
        t=np.arange(T-30*86400,T,60)
        close=42000+np.cumsum(rng.normal(0,10,len(t)))
        frame=pd.DataFrame(dict(time=t,open=close,high=close+1,low=close-1,close=close,volume=rng.uniform(.1,8,len(t))))
        m=models.train(frame,T-900)
        a=m.predict(frame.tail(1000),T)
        future=pd.concat([frame.tail(1000),pd.DataFrame([dict(time=T,open=1,high=2,low=1,close=2,volume=3)])])
        b=m.predict(future,T)
        self.assertEqual(a,b)
        self.assertAlmostEqual(a["v5"],(a["tree_cat"]+a["tree_light"])/2)
        self.assertEqual(a["reference"],close[-1])
        with self.assertRaises(ValueError):
            m.predict(frame.iloc[:-1],T)
