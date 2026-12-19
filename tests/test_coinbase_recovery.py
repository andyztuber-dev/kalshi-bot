import unittest
from unittest.mock import AsyncMock, Mock, patch
import httpx
from sqlalchemy import create_engine,select
from sqlalchemy.orm import sessionmaker
from backend.api import btc_routes as api
from backend.btcmarket import coinbase_windows as w
from backend.v5 import worker, coinbase, journal

T=1800000000


def minutes(n,end=T):
    return [(t,99.,102.,98.,101.,5.) for t in range(end-60*n,end,60)]


def base(t):
    return dict(ticker=f'BTCUSD-FIXED15M-{t}',reference_price=101,
                target='coinbase_direction_fixed_15m',generated_at=t+3,
                reference_time=t,due=t+900,prediction=dict(up=55))


def sample(t):
    return dict(reference=101.,v5=.51,cat=.6,tree_light=.51,tree_cat=.51,
                group="close",regime=0,momentum=0,fitted=t-900,evidence={})


class Recovery(unittest.IsolatedAsyncioTestCase):
    async def test_primary_outage_uses_exchange_in_correct_order(self):
        def handler(request):
            if request.url.host=='api.coinbase.com':
                return httpx.Response(503)
            self.assertEqual(request.url.host,'api.exchange.coinbase.com')
            self.assertEqual(request.method,'GET')
            return httpx.Response(200,json=[[T,2,6,4,5,7],[T-60,98,102,99,101,5]])
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            rows,source=await w.minutes(client,T,1)
        self.assertEqual(rows,minutes(1))
        self.assertEqual(source,'exchange')

    async def test_exact_repair_only_valid_closed_rows(self):
        a=minutes(241)
        bad=[(T-120,1,5,1,2,0),(T-120,2,1,2,3,1),(T-120,1,3,1,float('nan'),5)]
        primary=AsyncMock(return_value=a[:-2]+bad+[a[-1],a[-1]]+minutes(1,T+60))
        with patch.object(w,'exchange',return_value=[]):
            rows,_=await w.minutes(None,T,241,primary=primary)
            self.assertEqual((len(rows),w.streak(rows,T)),(240,1))
        with patch.object(w,'exchange',return_value=[a[-2],(T-60,98,106,98,105,1)]):
            rows,source=await w.minutes(None,T,241,primary=primary)
            self.assertEqual((rows,source),(a,'both'))

    async def test_healthy_does_not_query_backup(self):
        with patch.object(w,'exchange') as secondary:
            rows,source=await w.minutes(None,T,60,primary=AsyncMock(return_value=minutes(60)))
            self.assertEqual((source,w.streak(rows,T)),("advanced",60))
            secondary.assert_not_called()

    async def test_second_source_failure_keeps_valid_partial_history(self):
        with patch.object(w,'exchange',side_effect=httpx.ReadTimeout('down')):
            rows,source=await w.minutes(None,T,241,primary=AsyncMock(return_value=minutes(60)))
            self.assertEqual((source,w.streak(rows,T)),('advanced',60))
            with self.assertRaises(httpx.ReadTimeout):
                await w.minutes(None,T,1,primary=AsyncMock(side_effect=httpx.ReadTimeout('down')))

    async def test_actual_128_minute_gap_and_conditional_times(self):
        end=1797705000  # 12:30 Chicago, trades resumed at 12:13
        data=minutes(155,end-145*60)+minutes(17,end)
        c=w.coverage(data,end,'advanced')
        self.assertEqual(c['consecutive'],17)
        self.assertEqual(c['hybrid_at'],end+3*900)
        self.assertEqual(c['v5_at'],end+15*900)
        self.assertEqual(worker.training_cutoff(minutes(600,end-145*60)+minutes(17,end),end),end-10*900)
        self.assertIsNone(worker.training_cutoff(minutes(240,end),end))
        self.assertIsNone(w.coverage(data[:-1],end,'advanced')['v5_at'])
        self.assertIsNone(worker.training_cutoff(minutes(400,end-3*86400),end))

    async def test_v5_does_not_bridge_gap_or_backdate(self):
        db=journal.init(':memory:',T)
        self.addCleanup(db.close)
        e=worker.Experiment(db,None,None)
        e.models=Mock()
        e.models.predict.return_value=sample(T+900)
        with patch.object(worker,'time') as clock,patch.object(journal,'read_candles',return_value=[]), \
             patch.object(coinbase,'candles',return_value=minutes(59,T-241*60)+minutes(240)) as primary, \
             patch.object(w,'exchange',return_value=[]):
            clock.time.return_value=T+5
            await e.opening()
            e.models.predict.assert_not_called()
            self.assertEqual(e.snapshot()['coverage']['consecutive'],240)
            clock.time.return_value=T+72
            primary.return_value=minutes(241)
            await e.opening()
            e.models.predict.assert_not_called()
            clock.time.return_value=T+903
            primary.return_value=minutes(255,T+900)
            await e.opening()
            await e.opening()
            self.assertEqual(e.models.predict.call_count,1)
            snap=e.snapshot()
            self.assertEqual((snap['total'],snap['missing'],snap['live']['start']),(1,1,T+900))

    async def test_hybrid_requires_60_continuous_candles(self):
        cached=[dict(time=T-60,close=9001,volume=0)]
        with patch.object(api.candles_mod,'get_cached_candles',return_value=cached), \
             patch.object(w,'minutes',return_value=(minutes(59),'advanced')) as remote:
            self.assertFalse((await api._hybrid_inputs(T))[0])
            remote.return_value=minutes(60),'exchange'
            rows,c=await api._hybrid_inputs(T)
            self.assertEqual((len(rows),rows[-1]['close'],c['source']),(60,101,'exchange'))

    async def test_late_exact_close_not_loss_and_only_one_pair(self):
        db=journal.init(':memory:',T)
        self.addCleanup(db.close)
        journal.save(db,T,T+3,sample(T))
        journal.attach(db,T,base(T))
        e=worker.Experiment(db,None,None)
        with patch.object(worker,'time') as clock,patch.object(w,'minutes',return_value=([],'advanced')) as get:
            clock.time.return_value=T+1300
            await e.settle()
            await e.settle()
            self.assertEqual(get.await_count,1)
            snap=e.snapshot()
            self.assertEqual((snap['pending'],snap['no_close'],snap['pairs']),(0,1,0))
            self.assertTrue(snap['history'][0]['no_close'])
            clock.time.return_value=T+1800
            get.return_value=minutes(1,T+900),'exchange'
            await e.settle()
            await e.settle()
            snap=e.snapshot()
            self.assertEqual((snap['pending'],snap['no_close'],snap['pairs']),(0,0,1))
            self.assertEqual(snap['history'][0]['actual'],'BAJA')

    async def test_delayed_hybrid_close_keeps_saved_signal(self):
        engine=create_engine('sqlite://')
        self.addCleanup(engine.dispose)
        self.addCleanup(api._next_close_check.clear)
        with patch.object(api,'engine',engine),patch.object(api,'SessionLocal',sessionmaker(bind=engine)), \
             patch.object(api.time,'time',return_value=T+1300) as clock, \
             patch.object(w,'minutes',return_value=([],'advanced')) as get:
            api._hybrid_table()
            api._save_hybrid(base(T),T+900)
            result=await api.hybrid_history()
            self.assertEqual((result['no_close'],result['pending'],result['incorrect']),(1,0,0))
            with api.SessionLocal() as session:
                self.assertEqual(session.execute(select(api._hybrid_log.c.outcome)).scalar(),'pending')
            clock.return_value=T+1800
            get.return_value=minutes(1,T+900),'exchange'
            result=await api.hybrid_history()
            self.assertEqual((result['no_close'],result['incorrect']),(0,1))
            self.assertEqual(result['history'][0]['response'],base(T))

    async def test_fixed_audit_excludes_legacy_misses_and_overdue(self):
        from backend.btcmarket import direction_audit as audit
        def row(t,final):
            return dict(response=base(t),ticker=base(t)['ticker'],due=t+900,final_price=final,
                        outcome='correct' if final else 'pending')
        rows=[row(T,102),row(T+900,None),row(T+1800,None),
              dict(row(T-900,50),ticker=f'BTCUSD-15M-{T-900}')]
        with patch.object(audit.time,'time',return_value=T+2300):
            stats=audit.summarize(rows)
        self.assertTrue(stats['fixed'])
        self.assertEqual((stats['records'],stats['pending'],stats['no_close']),(3,1,1))
        self.assertEqual(stats['nonoverlapping']['samples'],1)
        self.assertEqual(stats['nonoverlapping']['accuracy'],1.)

    async def test_cache_refresh_is_closed_only_and_independent_of_older_repairs(self):
        from backend.btcmarket import candles
        from datetime import timezone
        from unittest.mock import MagicMock
        data=[dict(time=t,volume=1,close=1) for t in range(T-7*86400,T,60)]
        with patch('time.time',return_value=T+9),patch.object(w,'minutes',return_value=(minutes(5),'exchange')) as remote, \
             patch.object(candles,'get_cached_candles',return_value=data), \
             patch.object(candles,'SessionLocal',MagicMock()),patch.object(candles,'_upsert_candles') as save:
            await candles.backfill_direction_history()
            self.assertEqual(remote.call_args.args[1:],(T,5))
            rows=save.call_args.args[1]
            self.assertEqual(len(rows),5)
            self.assertEqual(rows[-1]['open_time'].replace(tzinfo=timezone.utc).timestamp(),T-60)
