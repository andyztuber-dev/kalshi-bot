"""BTC-USD outage-only variant. Its outputs never enter the primary comparison."""

import numpy as np
import pandas as pd
from . import STEP, models as m

MINUTES = 60


def inputs(c):
    # Every feature is defined solely by these 60 actual OHLCV bars.
    p = c.close
    change = np.log(p / c.open)
    risk = change.rolling(60).std()
    cols = {}
    for k in (1, 3, 5, 15, 30, 60):
        move = np.log(p / c.open.shift(k - 1))
        cols[f"z{k}"] = move / ((risk + 1e-8) * np.sqrt(k))
        cols[f"sign{k}"] = np.sign(move)
        low, high = c.low.rolling(k).min(), c.high.rolling(k).max()
        cols[f"rank{k}"] = (2 * p - high - low) / (high - low + 1e-8)
        if k in (5, 15, 30):
            cols[f"vol{k}"] = c.volume.rolling(k).mean() / (c.volume.rolling(60).mean() + 1e-8)
            cols[f"pressure{k}"] = (c.volume * np.sign(change)).rolling(k).sum() / (
                c.volume.rolling(k).sum() + 1e-8
            )
    for j in range(4):
        cols[f"lag{j}"] = np.sign(p.shift(15 * j) - c.open.shift(15 * j + 14))
    cols["risk60"] = risk
    cols["risk15"] = change.rolling(15).std()
    cols["reg"] = np.log((cols["risk15"] + 1e-7) / (risk + 1e-7))
    cols["trend"] = cols["z15"] * cols["reg"]
    cols["change"] = cols["sign15"] * cols["reg"]
    cols["hour1"] = np.sin(c.index * 2 * np.pi / m.DAY)
    cols["hour2"] = np.cos(c.index * 2 * np.pi / m.DAY)
    x = pd.DataFrame(cols, index=c.index)
    return (
        x.loc[(x.index % STEP == 0) & p.rolling(MINUTES).count().eq(MINUTES)].clip(-5, 5).dropna()
    )


def dataset(rows, cut):
    c = m.frame(rows, 60, cut)
    x = inputs(c)
    p = c.close
    # A training example requires both an uninterrupted lookback and outcome.
    good = p.rolling(MINUTES + 15).count().shift(-15).eq(MINUTES + 15)
    x = x.loc[good.loc[x.index] & (x.index >= cut - 30 * m.DAY)]
    y = (p.shift(-15) > p).loc[x.index].astype(int)
    return x, y


def fit(x, y):
    bounds = tuple(x.risk60.quantile([1 / 3, 2 / 3]))
    a = m.regimes(x, bounds)
    w = y.map((len(y) / (2 * y.value_counts())).to_dict()).to_numpy()
    light = m.LGBMClassifier(
        n_estimators=85,
        max_depth=4,
        num_leaves=12,
        min_child_samples=60,
        reg_lambda=12.0,
        learning_rate=0.035,
        n_jobs=1,
        verbosity=-1,
        random_state=14,
    )
    return (m.cat().fit(a, y, sample_weight=w), light.fit(a, y, sample_weight=w), bounds)


def scores(pair, x):
    a, b, limits = pair
    v = m.regimes(x, limits)
    return np.array([a.predict_proba(v, thread_count=1)[:, 1], b.predict_proba(v)[:, 1]])


def check(x, y):
    if x.empty:
        raise ValueError("insufficient recovery history")
    day = x.index[-1] + STEP - 7 * m.DAY
    tr = x.index + STEP < day
    te = x.index >= day
    if tr.sum() < 1900 or te.sum() < 550 or y.loc[tr].nunique() != 2:
        raise ValueError("insufficient recovery history")
    preds = scores(fit(x.loc[tr], y.loc[tr]), x.loc[te]).mean(axis=0)
    actual = y.loc[te].to_numpy()
    return dict(
        n=int(len(actual)),
        hits=int(((preds >= 0.5) == actual).sum()),
        brier=float(np.mean((preds - actual) ** 2)),
        null=float(np.mean((y.loc[tr].mean() - actual) ** 2)),
        up=int(actual.sum()),
    )


class HourModel:
    """An independent short-window model. A score is never a calibrated probability."""

    def __init__(self, rows, cutoff):
        x, y = dataset(rows, cutoff)
        self.validation = check(x, y)
        self.pair = fit(x, y)
        self.asof = cutoff
        self.n = len(x)

    def predict(self, rows, start):
        if start % STEP or not self.asof <= start <= self.asof + 2 * m.DAY:
            raise ValueError("invalid recovery model timestamp")
        c = m.frame(rows, 60, start).tail(MINUTES)
        if len(c) != MINUTES or c.close.isna().any():
            raise ValueError("missing recovery minute")
        x = inputs(c)
        if len(x) != 1 or x.index[-1] != start:
            raise ValueError("incomplete recovery input")
        a, b = map(float, scores(self.pair, x)[:, 0])
        return dict(
            reference=float(c.close.iloc[-1]),
            direction=m.direction((a + b) / 2),
            cat=m.direction(a),
            light=m.direction(b),
            trained=self.asof,
        )
