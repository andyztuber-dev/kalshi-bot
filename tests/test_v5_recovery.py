"""Prospective, Coinbase-only short lookback. Never a primary or a paired call."""

import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

import numpy as np
import pandas as pd
from fastapi import Response

from backend.btcmarket import coinbase_windows as windows
from backend.v5 import journal, models, recovery, routes, worker

T = 1800000000


def bars(n, end=T):
    return [(t, 99.0, 102.0, 98.0, 100.0, 5.0) for t in range(end - 60 * n, end, 60)]


def short(t=T):
    return dict(reference=100.0, direction="SUBE", cat="SUBE", light="BAJA", trained=t - 60)


def primary(t=T):
    return dict(
        reference=100.0,
        v5=0.58,
        cat=0.42,
        group="clear",
        tree_cat=0.6,
        tree_light=0.56,
        regime=0,
        momentum=1,
        fitted=t - 60,
        evidence={},
    )


class RecoveryModel(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        rng = np.random.default_rng(35)
        t = np.arange(T - 31 * 86400, T, 60)
        p = 50000 + np.cumsum(rng.normal(0, 12, len(t) + 1))
        a, b = p[:-1], p[1:]
        cls.rows = pd.DataFrame(
            dict(
                time=t,
                open=a,
                close=b,
                high=np.maximum(a, b) + 1,
                low=np.minimum(a, b) - 1,
                volume=rng.uniform(0.1, 8, len(t)),
            )
        )
        cls.model = recovery.HourModel(cls.rows, T - 900)

    def test_only_last_hour_and_no_future(self):
        recent = self.rows.tail(60)
        c = models.frame(self.rows, 60, T)
        pd.testing.assert_frame_equal(recovery.inputs(c).tail(1), recovery.inputs(c.tail(60)))
        a = self.model.predict(recent, T)
        self.assertEqual(self.model.validation["n"], 672)
        self.assertEqual(a["reference"], recent.close.iloc[-1])
        self.assertEqual(
            a,
            self.model.predict(
                pd.concat(
                    [
                        self.rows,
                        pd.DataFrame([dict(time=T, open=4, high=5, low=1, close=2, volume=900)]),
                    ]
                ),
                T,
            ),
        )
        self.assertIn(a["direction"], ["SUBE", "BAJA"])

    def test_missing_first_interior_or_last_is_never_filled(self):
        for i in (-60, -31, -1):
            with self.assertRaises(ValueError):
                self.model.predict(self.rows.drop(self.rows.index[i]), T)
        for t in (T + 1, T - 1800, T + 2 * 86400):
            with self.assertRaises(ValueError):
                self.model.predict(self.rows, t)

    def test_train_excludes_labels_or_features_spanning_a_break(self):
        data = self.rows.tail(600)
        s = T - 3600
        missing = s + 120
        x, y = recovery.dataset(data[data.time != missing], T)
        self.assertNotIn(s, x.index)
        self.assertNotIn(s + 900, x.index)
        self.assertIn(s - 900, x.index)
        self.assertEqual(x.index[-1], s - 900)
        self.assertTrue(x.index.equals(y.index))
        with self.assertRaises(ValueError):
            recovery.HourModel(data, T)


class Storage(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name)
        self.db = journal.init(self.path / "journal.db", T)
        self.addCleanup(self.db.close)

    def test_immutable_and_separate_through_restart(self):
        self.assertTrue(journal.save_recovery(self.db, T, T + 7, short()))
        db = journal.init(self.path / "journal.db", T + 20)
        self.addCleanup(db.close)
        self.assertFalse(journal.save_recovery(db, T, T + 22, dict(short(), direction="BAJA")))
        self.assertFalse(journal.save(db, T, T + 25, primary()))
        self.assertEqual(journal.summarize(db, T + 200)["recovery"]["live"]["direction"], "SUBE")
        journal.settle(db, T, 110, T + 899)
        snap = journal.summarize(db, T + 1201)
        self.assertIsNone(snap["recovery"]["live"])
        self.assertEqual(snap["recovery"]["no_close"], 1)
        journal.settle(db, T, 110, T + 1400)
        journal.settle(db, T, 90, T + 1800)
        s = journal.summarize(db, T + 1800)
        self.assertEqual(
            (s["pairs"], s["total"], s["stats"]["v5"]["n"], s["book_count"]), (0, 0, 0, 0)
        )
        self.assertEqual(
            (s["recovery"]["hits"], s["recovery"]["n"], s["recovery"]["no_close"]), (1, 1, 0)
        )
        self.assertEqual(journal.evidence(db, primary(), T + 1800)["n"], 0)

    def test_invalid_attempts_and_primary_priority(self):
        for t, made in [(T - 900, T - 898), (T, T - 1), (T, T + 60), (T + 1, T + 12)]:
            self.assertFalse(journal.save_recovery(self.db, t, made, short(t)))
        for bad in [
            dict(trained=T + 1),
            dict(trained=T - 3 * 86400),
            dict(reference=0),
            dict(reference=float("nan")),
            dict(cat="UNKNOWN"),
        ]:
            self.assertFalse(journal.save_recovery(self.db, T, T + 5, dict(short(), **bad)))
        self.assertTrue(journal.save(self.db, T, T + 6, primary()))
        self.assertFalse(journal.save_recovery(self.db, T, T + 8, short()))

    def test_stale_or_expired_status_hides_direction(self):
        journal.save_recovery(self.db, T, T + 8, short())
        with patch.object(routes, "ROOT", self.path), patch.object(routes, "time") as tm:
            for published, now, visible in [
                (T + 10, T + 11, True),
                (T + 10, T + 35, False),
                (T + 899, T + 900, False),
            ]:
                tm.time.return_value = now
                s = dict(journal.summarize(self.db, published), updated=published)
                (self.path / "status.json").write_text(json.dumps(s))
                self.assertEqual(bool(routes.status(Response())["recovery"]["live"]), visible)


class Worker(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.db = journal.init(":memory:", T)
        self.addCleanup(self.db.close)
        self.e = worker.Experiment(self.db, None, None)
        self.e.models = Mock()
        self.e.hour = Mock()
        self.e.hour.predict.return_value = short()
        self.e.models.predict.return_value = primary(T + 900)

    async def test_59_wait_60_recovery_241_normal_and_exact_close(self):
        with (
            patch.object(worker, "time") as tm,
            patch.object(journal, "read_candles", return_value=[]),
            patch.object(windows, "minutes", return_value=(bars(59), "advanced")) as source,
        ):
            tm.time.return_value = T + 8
            await self.e.opening()
            self.e.hour.predict.assert_not_called()
            source.return_value = (bars(60), "advanced")
            await self.e.opening()
            source.return_value = (bars(241), "advanced")
            await self.e.opening()
            self.e.models.predict.assert_not_called()
            self.e.hour.predict.assert_called_once_with(bars(60), T)
            self.assertIsNone(self.e.snapshot()["live"])
            tm.time.return_value = T + 910
            source.return_value = (bars(241, T + 900), "advanced")
            await self.e.opening()
            self.e.models.predict.assert_called_once()
            self.assertIsNone(self.e.snapshot()["recovery"]["live"])
            source.return_value = (bars(1, T + 900), "exchange")
            await self.e.settle()
            self.assertEqual(source.call_args.args[1:], (T + 900, 1))
            s = self.e.snapshot()
            self.assertEqual((s["total"], s["pairs"], s["live"]["start"]), (1, 0, T + 900))
            self.assertEqual(s["recovery"]["history"][0]["actual"], "BAJA")
            self.assertEqual(s["recovery"]["hits"], 0)

    async def test_late_inference_is_dropped(self):
        with (
            patch.object(worker, "time") as tm,
            patch.object(windows, "minutes", return_value=(bars(240), "advanced")),
        ):
            tm.time.side_effect = [T + 10, T + 60]
            await self.e.opening()
            self.e.hour.predict.assert_called_once_with(bars(60), T)
            self.assertFalse(journal.recovery_summary(self.db, T + 80)["history"])

    async def test_backup_failure_keeps_primary_ready(self):
        fitted = Mock(asof=T, samples=2800)
        with (
            patch.object(worker, "time") as tm,
            patch.object(journal, "read_candles", return_value=bars(33000)),
            patch.object(models, "train", return_value=fitted),
            patch.object(recovery, "HourModel", side_effect=ValueError()),
            self.assertLogs("coinbase.v5", level="ERROR"),
        ):
            tm.time.return_value = T + 10
            await self.e.train()
            self.assertIs(self.e.models, fitted)
            self.assertIsNone(self.e.hour)
            self.assertEqual(self.e.state["training"], "ready")
