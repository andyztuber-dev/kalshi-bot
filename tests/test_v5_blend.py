"""Independent, forward-only 50/50 trial using fixed BTC-USD forecasts."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi import Response

from backend.v5 import STEP, journal as j, routes, worker

T = 1800000000


def v5(t, score):
    return dict(reference=100., v5=score, tree_cat=score, tree_light=score,
                group="clear", regime=1, momentum=.2, fitted=t-60, evidence={})


def hybrid(t, pct):
    return dict(status="ok", reference_price=100., ticker=f"BTCUSD-FIXED15M-{t}",
                target="coinbase_direction_fixed_15m", generated_at=t+4, horizon_seconds=STEP,
                reference_time=t, due=t+STEP, prediction={"up":pct, "down":100-pct})


class BlendTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.path = self.folder/"test.sqlite3"
        self.db = j.init(self.path,T)
        self.addCleanup(self.db.close)

    def add(self,t,score,pct):
        self.assertTrue(j.save(self.db,t,t+2,v5(t,score)))
        self.assertTrue(j.attach(self.db,t,json.dumps(hybrid(t,pct)),t+6))

    def test_uses_scores_once_no_revision_on_restart(self):
        self.add(T,.66,42)
        other = j.init(self.path,T+33)
        self.addCleanup(other.close)
        self.assertFalse(j.attach(other,T,hybrid(T,1),T+34))
        score,stamp = other.execute("SELECT score,made FROM blend_calls").fetchone()
        self.assertAlmostEqual(score,.54)
        self.assertEqual(stamp,T+6)
        snap = j.summarize(other,T+35)
        self.assertEqual((snap["blend"]["total"],snap["blend"]["pending"],snap["blend"]["n"]),(1,1,0))
        self.assertEqual(snap["blend"]["first"],T)
        self.assertEqual(snap["live"]["directions"],dict(v5="SUBE",base="BAJA",blend="SUBE"))
        self.assertEqual(snap["blend"]["live"]["made"],stamp)
        self.assertIsNone(j.summarize(other,T+STEP)["blend"]["live"])

    def test_one_denominator_with_exact_price_tie_and_delayed_close(self):
        self.add(T,.56,30)
        j.settle(self.db,T,100,T+STEP-1)
        self.assertEqual(j.summarize(self.db,T+STEP+302)["blend"]["no_close"],1)
        j.settle(self.db,T,100,T+STEP+360)
        j.settle(self.db,T,110,T+STEP+390)
        self.add(T+STEP,.6,40)  # An exact 0.5 prediction is SUBE.
        j.settle(self.db,T+STEP,103,T+2*STEP+10)
        s = j.summarize(self.db,T+2*STEP+20)
        b = s["blend"]
        self.assertEqual((b["n"],b["hits"],b["v5_hits"],b["base_hits"]),(2,2,1,1))
        self.assertEqual((b["pending"],b["no_close"],b["missing"]),(0,0,0))
        self.assertEqual(s["history"][1]["actual"],"BAJA")
        self.assertEqual(s["pairs"],2)
        self.assertEqual((s["stats"]["base"]["hits"],s["stats"]["v5"]["hits"]),(1,1))

    def test_excludes_mismatched_early_or_late_and_invalid_inputs(self):
        for i,(change,observed) in enumerate([
                (dict(reference_price=100.01),7), (dict(reference_time=T-1),7),
                (dict(ticker="KALSHI"),7), (dict(target="wrong"),7),
                (dict(due=T+5),7), (dict(generated_at=T+60),7),
                (dict(horizon_seconds=60),7), (dict(status="waiting"),7),
                (dict(prediction={"up":float("nan")}),7), (dict(prediction={"up":101}),7),
                ({},3), ({},60), ({},STEP+10)]):
            t = T+i*STEP
            self.assertTrue(j.save(self.db,t,t+2,v5(t,.8)))
            self.assertFalse(j.attach(self.db,t,{**hybrid(t,40),**change},t+observed))
        self.assertEqual(self.db.execute("SELECT count(*) FROM blend_calls").fetchone()[0],0)

    def test_restore_preexisting_journal_and_keep_late_baseline_separate(self):
        j.save(self.db,T,T+2,v5(T,.81))
        j.settle(self.db,T,105,T+STEP+2)
        j.attach(self.db,T,hybrid(T,30),T+STEP+5)
        before = j.summarize(self.db,T+STEP+123)
        self.assertEqual((before["pairs"],before["blend"]["n"]),(1,0))
        self.db.executescript("DROP TABLE blend_calls; DROP TABLE blend_experiment;")
        migrated = j.init(self.path,T+STEP+123)
        self.addCleanup(migrated.close)
        restored = j.summarize(migrated,T+STEP+123)
        self.assertEqual(restored["history"],before["history"])
        self.assertEqual(restored["stats"],before["stats"])
        self.assertEqual(restored["blend"]["first"],T+2*STEP)
        self.assertEqual(restored["blend"]["missing"],0)
        self.assertEqual(restored["blend"]["total"],0)
        self.assertNotIn("blend",restored["history"][0]["directions"])

    def test_does_not_mix_in_backup_or_count_an_unconfirmed_price(self):
        short = dict(reference=100.,direction="SUBE",cat="SUBE",light="SUBE",trained=T-60)
        self.assertTrue(j.save_recovery(self.db,T,T+6,short))
        self.assertFalse(j.attach(self.db,T,hybrid(T,66),T+9))
        self.add(T+STEP,.6,58)
        # The first window used recovery. The third still has time to issue.
        early = j.summarize(self.db,T+2*STEP+30)["blend"]
        self.assertEqual((early["missing"],early["pending"],early["no_close"]),(1,1,0))
        # Now both recovery and the unissued third window are missing.
        s = j.summarize(self.db,T+2*STEP+301)
        b = s["blend"]
        self.assertEqual((b["total"],b["missing"],b["no_close"],b["n"]),(1,2,1,0))
        self.assertEqual(s["recovery"]["no_close"],1)

    def test_no_overflow_into_frozen_cohort(self):
        for i in range(502):
            t = T+i*STEP
            self.add(t,.8,40)
            j.settle(self.db,t,110,t+STEP+2)
        s = j.summarize(self.db,T+502*STEP+10)
        self.assertEqual((s["pairs"],s["stats"]["v5"]["hits"]),(500,500))
        self.assertEqual((s["blend"]["n"],s["blend"]["hits"],s["blend"]["base_hits"]),(502,502,0))

    def test_status_hides_stale_and_expired_windows(self):
        self.add(T,.68,51)
        with patch.object(routes,"ROOT",self.folder),patch.object(routes,"time") as clock:
            for stamp,now,visible in [(T+11,T+12,True),(T+11,T+35,False),(T+898,T+900,False)]:
                clock.time.return_value = now
                (self.folder/"status.json").write_text(json.dumps(dict(j.summarize(self.db,stamp),updated=stamp)))
                result = routes.status(Response())
                self.assertEqual(bool(result["blend"]["live"]),visible)
                self.assertEqual(bool(result["live"]),visible)


class MatchingTest(unittest.IsolatedAsyncioTestCase):
    async def test_observation_time_after_io_and_repeated_worker_wakeups(self):
        db = j.init(":memory:",T)
        self.addCleanup(db.close)
        e = worker.Experiment(db,None,None)
        with patch.object(worker,"time") as tm,patch.object(j,"read_base") as read:
            for i,delay in enumerate([59.99,60.01]):
                t = T+i*STEP
                j.save(db,t,t+2,v5(t,.48))
                read.return_value = hybrid(t,56)
                tm.time.side_effect = [t+5,t+delay,t+70]
                await e.match()
                await e.match()
                j.settle(db,t,110,t+STEP+2)
            s = j.summarize(db,T+2*STEP+5)
            self.assertEqual((s["pairs"],s["blend"]["total"],s["blend"]["hits"]),(2,1,1))
            self.assertEqual((s["blend"]["v5_hits"],s["blend"]["base_hits"]),(0,1))
