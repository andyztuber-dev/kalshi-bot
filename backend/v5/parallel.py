"""Prospective BTC-USD research. No market orders or trading credentials."""
import json
from dataclasses import dataclass

from . import STEP

KEYS = ("xgb", "pressure", "three", "four", "five")


def inputs(c):
    """Volume pressure is an OHLCV proxy, not observed trade aggressor size."""
    import numpy as np
    import pandas as pd
    from . import models
    price = models.features(c)[0]
    signed = c.volume * np.sign(c.close.diff())
    location = (2*c.close-c.high-c.low)/(c.high-c.low+1e-8)
    flow = {}
    for n in (3, 15, 60):
        mass = c.volume.rolling(n).sum()
        flow[f"signed{n}"] = signed.rolling(n).sum()/mass
        flow[f"location{n}"] = (location*c.volume).rolling(n).sum()/mass
        flow[f"relative{n}"] = (mass/n/c.volume.rolling(240).mean()).clip(0,10)
    return price, pd.DataFrame(flow).loc[price.index]


@dataclass
class Trial:
    asof: int
    samples: int
    tree: object
    flow: object

    def predict(self, rows, start, reference):
        from . import models
        if not self.asof <= start <= self.asof+2*models.DAY:
            raise ValueError("trial model outside its valid window")
        c = models.frame(rows,60,start).tail(241)
        if len(c)!=241 or c.isna().any().any() or c.close.iloc[-1]!=reference:
            raise ValueError("invalid trial candles")
        x,f = inputs(c)
        return (float(self.tree.predict_proba(x.tail(1))[0,1]),
                float(self.flow.predict_proba(f.tail(1))[0,1]))


def train(rows, cutoff):
    from xgboost import XGBClassifier
    from . import models
    c = models.frame(rows,60,cutoff)
    x,f = inputs(c)
    # Require the full lookback and all 15 outcome candles on each training row.
    valid = c.close.rolling(256).count().shift(-15).eq(256)
    ids = x.index[(x.index>=cutoff-30*models.DAY+241*60)&(x.index+STEP<=cutoff)]
    ids = ids[valid.loc[ids]]
    y = (c.close.shift(-15).loc[ids]>c.close.loc[ids]).astype(int)
    if len(ids)<2000 or y.nunique()!=2 or cutoff-ids[-1]>3600:
        raise ValueError("insufficient trial history")
    tree = XGBClassifier(n_estimators=80,max_depth=3,min_child_weight=20,
                         learning_rate=.035,reg_lambda=12,subsample=.9,
                         tree_method="hist",random_state=14,n_jobs=1)
    tree.fit(x.loc[ids],y)
    flow = models.logit(.01).fit(f.loc[ids],y)
    return Trial(cutoff,len(ids),tree,flow)


def imbalance(book):
    """Mean imbalance of resting sizes over the validated pre-open sequence."""
    if not book:
        return None
    import numpy as np
    from . import depth
    levels = depth.decode(book)
    asks = np.expm1(levels[:,1::4].astype(float)).sum(axis=1)
    bids = np.expm1(levels[:,3::4].astype(float)).sum(axis=1)
    if not (np.isfinite(asks+bids).all() and (asks>0).all() and (bids>0).all()):
        return None
    return float(((bids-asks)/(bids+asks)).mean())


def init(db):
    db.execute("""CREATE TABLE IF NOT EXISTS trial_calls(
        t INTEGER PRIMARY KEY REFERENCES calls(t), made REAL NOT NULL CHECK(made>=t AND made<t+60),
        fitted INTEGER NOT NULL CHECK(fitted<=t), xgb REAL NOT NULL CHECK(xgb BETWEEN 0 AND 1),
        pressure REAL NOT NULL CHECK(pressure BETWEEN 0 AND 1),
        imbalance REAL CHECK(imbalance BETWEEN -1 AND 1),
        combined_at REAL CHECK(combined_at>=made AND combined_at<t+60),
        three REAL, four REAL, five REAL)""")


def save(db,t,made,fitted,reference,scores,book_pressure):
    x,p = scores
    if not (t<=made<t+60 and t-172800<=fitted<=t and 0<=x<=1 and 0<=p<=1):
        return False
    row = db.execute("SELECT made,data,final FROM calls WHERE t=?",(t,)).fetchone()
    if (not row or row["made"]>made or row["final"] is not None
            or json.loads(row["data"])["reference"]!=reference):
        return False
    with db:
        saved = db.execute("""INSERT INTO trial_calls(t,made,fitted,xgb,pressure,imbalance)
            VALUES(?,?,?,?,?,?) ON CONFLICT(t) DO NOTHING""",(t,made,fitted,x,p,book_pressure))
    return saved.rowcount==1


def combine(db,t,now):
    """Whichever independent forecast arrived last triggers a single freeze."""
    if not t<=now<t+60:
        return False
    r = db.execute("""SELECT a.xgb,a.pressure,b.score,c.data FROM trial_calls a
        JOIN blend_calls b USING(t) JOIN calls c USING(t)
        WHERE t=? AND a.combined_at IS NULL AND c.final IS NULL AND a.made<=? AND b.made<=?""",
        (t,now,now)).fetchone()
    if not r:
        return False
    depth = json.loads(r["data"]).get("depth")
    total = 2*r["score"]+r["xgb"]
    full = total+r["pressure"]
    five = (full+depth)/5 if depth is not None and 0<=depth<=1 else None
    with db:
        out = db.execute("""UPDATE trial_calls SET combined_at=?,three=?,four=?,five=?
            WHERE t=? AND combined_at IS NULL""",(now,total/3,full/4,five,t))
    return out.rowcount==1


def summary(db,now,side,outcome):
    from .quality import verified
    fixes=verified(db,0,now,now)
    stats = {k:dict(n=0,hits=0,v5_hits=0,paired=0,base_hits=0,blend_hits=0,paired_hits=0)
             for k in KEYS}
    result = dict(stats=stats,latest=[],live=None)
    for row in db.execute("""SELECT a.*,c.data,c.final,c.base,b.score AS blend
            FROM trial_calls a JOIN calls c USING(t) LEFT JOIN blend_calls b USING(t)
            WHERE a.made<=? ORDER BY a.t DESC""",(now,)):
        t = row["t"]
        data = json.loads(row["data"])
        actual = outcome(data,fixes.get(row["t"],row["final"])) if row["final"] is not None else None
        paired = row["combined_at"] is not None and row["combined_at"]<=now
        values = {k:side(row[k]) for k in KEYS if row[k] is not None and
                  (k in ("xgb","pressure") or paired)}
        if len(result["latest"])<20:
            item = dict(start=t,end=t+STEP,made=row["made"],reference=data["reference"],
                        combined_at=row["combined_at"] if paired else None,
                        directions=values,imbalance=row["imbalance"],actual=actual)
            result["latest"].append(item)
            if t<=now<t+STEP and actual is None:
                result["live"] = item
        if actual is None:
            continue
        for key,direction in values.items():
            s = stats[key]
            s["n"] += 1
            s["hits"] += int(direction==actual)
            s["v5_hits"] += int(side(data["v5"])==actual)
            if paired:
                s["paired"] += 1
                s["paired_hits"] += int(direction==actual)
                s["base_hits"] += int(side(row["base"])==actual)
                s["blend_hits"] += int(side(row["blend"])==actual)
    return result
