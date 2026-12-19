"""A fixed, causal forecast from BTC-USD candles only. All indices are UTC seconds."""
import math
from dataclasses import dataclass

import numpy as np
import pandas as pd
from catboost import CatBoostClassifier
from lightgbm import LGBMClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from . import STEP

DAY = 86400


def frame(rows, step, end):
    # Ignore live placeholders and never carry a price across a missing minute.
    f = pd.DataFrame(rows, columns=["time","open","high","low","close","volume"]).astype(float)
    f = f.loc[np.isfinite(f).all(axis=1) & (f.time % step == 0) &
              (f.time + step <= end) & (f.volume > 0) & (f.low > 0) &
              (f.low <= f[["open","close"]].min(axis=1)) &
              (f.high >= f[["open","close"]].max(axis=1))]
    if f.empty:
        raise ValueError("no closed BTC candles")
    f = f.drop_duplicates("time", keep="last").set_index("time").sort_index()
    f.index = f.index.astype("int64") + step
    return f.reindex(range(max(f.index.min(), end - (366 if step == STEP else 32)*DAY),
                           end + 1, step))


def features(c):
    p = c.close
    r = np.log(p).diff()
    multi, signed, vol = {}, {}, {}
    for period in (1,3,5,15,30,60,120,240):
        ret = np.log(p / p.shift(period))
        multi[f"z{period}"] = ret / ((r.rolling(max(60,period)).std()+1e-8)*math.sqrt(period))
        multi[f"sign{period}"] = np.sign(ret)
        low, high = c.low.rolling(period).min(), c.high.rolling(period).max()
        multi[f"rank{period}"] = (2*p-high-low)/(high-low+1e-8)
        if period in (5,15,60):
            multi[f"vol{period}"] = c.volume.rolling(period).mean()/(c.volume.rolling(240).mean()+1e-8)
            multi[f"pressure{period}"] = (c.volume*np.sign(r)).rolling(period).sum()/(c.volume.rolling(period).sum()+1e-8)
    for j in range(8):
        signed[f"lag{j}"] = np.sign(p.shift(j*15)-p.shift((j+1)*15))
    multi["reg"] = np.log((r.rolling(15).std()+1e-7)/(r.rolling(240).std()+1e-7))
    multi["trend"] = multi["z15"]*multi["reg"]
    multi["change"] = multi["sign15"]*multi["reg"]
    multi["hour1"] = np.sin(c.index/DAY*2*np.pi)
    multi["hour2"] = np.cos(c.index/DAY*2*np.pi)
    for n in (15,60,240):
        vol[f"risk{n}"] = r.ewm(span=n,adjust=False,min_periods=15).std()
    vol["transition"] = (vol["risk15"]/vol["risk240"].clip(lower=1e-8)).clip(.1,10)
    vol["acceleration"] = (vol["risk60"]/vol["risk240"].clip(lower=1e-8)).clip(.1,10)
    valid = (c.index%STEP==0) & (p.rolling(60).count()==60)
    a = pd.DataFrame(multi,index=c.index)[valid].clip(-5,5).fillna(0)
    b = pd.DataFrame(signed,index=c.index)[valid].fillna(0)
    return a, b, a.join(pd.DataFrame(vol,index=c.index)).join(b).fillna(0)


def regimes(x, bounds):
    x = x.copy()
    x["regime"] = (x.risk60>bounds[1]).astype(float)-(x.risk60<bounds[0]).astype(float)
    x["moveXreg"] = x.regime*x.sign15
    return x


def cat():
    return CatBoostClassifier(iterations=85, depth=4, learning_rate=.035, l2_leaf_reg=12,
                              thread_count=1, verbose=False, random_seed=14, allow_writing_files=False)


def logit(c):
    return make_pipeline(StandardScaler(), LogisticRegression(C=c, max_iter=500))


def direction(score):
    if not math.isfinite(score) or not 0 <= score <= 1:
        raise ValueError("invalid score")
    return "SUBE" if score >= .5 else "BAJA"


@dataclass
class Models:
    asof: int
    samples: int
    bounds: tuple
    boosted: object
    light: object
    plain: object
    multi: object
    signs: object
    refit: tuple

    def predict(self, rows, start, annual=None, quarters=None):
        if start % STEP or not self.asof <= start <= self.asof + 2*DAY:
            raise ValueError("wrong time or stale model")
        c = frame(rows,60,start)
        if len(c)<241 or c.close.tail(241).isna().any():
            raise ValueError("incomplete candle history")
        a,b,x = (part.tail(1) for part in features(c))
        if x.empty or x.index[-1]!=start:
            raise ValueError("wrong boundary")
        x = regimes(x,self.bounds)
        p = float(self.boosted.predict_proba(x, thread_count=1)[0,1])
        q = float(self.light.predict_proba(x)[0,1])
        v5 = (p+q)/2
        plain = float(self.plain.predict_proba(a, thread_count=1)[0,1])
        agree = direction(p)==direction(q)
        group = "disagree" if not agree else "clear" if abs(v5-.5)>=.05 else "close"
        result = dict(v5=v5, cat=plain, tree_cat=p, tree_light=q,
                      group=group, regime=int(x.regime.iloc[0]),
                      momentum=float(a.z15.iloc[0]), reference=float(c.close.iloc[-1]),
                      fitted=self.asof, samples=self.samples)
        if annual is not None and quarters is not None:
            try:
                # Reuse only the pure feature transform, never its live signals.
                from backend.btcmarket.hybrid_model import build_features
                raw = c.reset_index(names='time')
                raw.time -= 60
                core = build_features(raw)[0].tail(1)
                models,weights = self.refit
                recent = sum(w*m.predict_proba(core)[:,1][0] for m,w in zip(models,weights))
                blend = (recent + self.multi.predict_proba(a)[0,1] +
                         self.signs.predict_proba(b)[0,1] + plain)/4
                z = frame(quarters,STEP,start)
                if len(z)>=97 and not z.close.tail(97).isna().any() and z.close.iloc[-1]==result["reference"]:
                    year = annual.predict_proba(long_features(z).tail(1))[0,1]
                    result["mix"] = float((blend+year)/2)
            except (KeyError,ValueError,IndexError):
                pass  # The optional comparator cannot invalidate a V5 signal.
        for key in ("v5","cat","mix"):
            if key in result:
                direction(result[key])
        return result


def train(rows, cutoff):
    from backend.btcmarket.hybrid_model import build_features, train_model
    from sklearn.base import clone
    frame30 = frame(rows,60,cutoff)
    a,b,x = features(frame30)
    close = frame30.close
    future = close.shift(-15)
    ids = x.index[(x.index>=cutoff-30*DAY+3660) & (x.index+STEP<=cutoff)]
    # Apply the same continuity rule in training and live inference. Also exclude
    # labels that would straddle an interruption inside the 15-minute outcome.
    intact = close.rolling(241+15).count().shift(-15).eq(241+15)
    ids = ids[intact.loc[ids]]
    target = (future.loc[ids]>close.loc[ids]).astype(int)
    if len(ids)<2000 or target.nunique()!=2 or cutoff-ids[-1]>3600:
        raise ValueError("waiting for 30-day history")
    bounds = tuple(x.loc[ids,"risk60"].quantile([1/3,2/3]))
    inputs = regimes(x.loc[ids],bounds)
    sw = target.map((len(target)/(2*target.value_counts())).to_dict()).to_numpy()
    tree = cat().fit(inputs,target,sample_weight=sw)
    light = LGBMClassifier(n_estimators=85, max_depth=4, num_leaves=12, min_child_samples=60,
                           reg_lambda=12., learning_rate=.035, n_jobs=1, verbosity=-1, random_state=14)
    light.fit(inputs,target,sample_weight=sw)
    # The 30/365 comparison uses fresh clones, not the production instances.
    raw = frame30[frame30.index > cutoff-30*DAY+60].dropna().reset_index(names="time")
    raw.time -= 60
    templates,weights,_ = train_model(raw)
    core = build_features(raw)[0]
    core.index += 60
    use = ids.intersection(core.dropna().index)
    refitted = [clone(m).fit(core.loc[use],target.loc[use]) for m in templates]
    return Models(cutoff,len(ids),bounds,tree,light,cat().fit(a.loc[ids],target),
                  logit(.003).fit(a.loc[ids],target),logit(.01).fit(b.loc[ids],target),
                  (refitted,weights))


def long_features(q):
    p = q.close
    r = np.log(p).diff()
    sig = (r.pow(2).rolling(96).mean()**.5).clip(lower=.00001)
    cols = {}
    for i in (1,2,4,8,16,32,96):
        gain = np.log(p/p.shift(i))
        lo,hi = q.low.rolling(i).min(),q.high.rolling(i).max()
        cols[f"move{i}"] = np.sign(gain)
        cols[f"ret{i}"] = (gain/(np.sqrt(i)*sig)).clip(-4,4)
        cols[f"rank{i}"] = (2*p-hi-lo)/(hi-lo+1e-7)
        if i<=8:
            vol = np.log(q.volume.rolling(i).mean()/q.volume.rolling(96).median()).clip(-3,3)
            cols[f"vol{i}"] = vol
            cols[f"volsign{i}"] = np.sign(gain)*vol
            cols[f"scale{i}"] = np.sign(gain)*np.log((hi-lo).clip(lower=1)/p/sig/np.sqrt(i)).clip(-3,3)
    for i in range(1,8):
        cols[f"prev{i}"] = np.sign(r.shift(i))
    return pd.DataFrame(cols,index=q.index).replace([np.inf,-np.inf],np.nan).fillna(0)


def train_year(rows,end):
    q = frame(rows,STEP,end)
    p = q.close
    mask = (q.index>=end-365*DAY)&(q.index+STEP<end)&p.rolling(98).count().shift(-1).eq(98)
    if mask.sum()<34000 or q.index.min()>end-365*DAY+STEP:
        raise ValueError("waiting for annual history")
    return logit(.002).fit(long_features(q)[mask],(p.shift(-1)>p)[mask].astype(int))
